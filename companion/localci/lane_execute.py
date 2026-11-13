#!/usr/bin/env python3
"""Per-lane PostgreSQL isolation, lock handling, reports, and execution."""

from __future__ import annotations

import fcntl
import json
import os
import pwd
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager, nullcontext
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote, urlsplit

import pgcluster
from lane_runtime import _run_through_heavy, _exec_plan
from lane_workflow import Lane, LaneError, Step


def _lane_record(lane: Lane, selection_reason: str) -> dict[str, Any]:
    return {
        "lane": lane.lane_id,
        "workflow": lane.workflow.path.name,
        "job": lane.job.job_id,
        "display_name": lane.display_name,
        "trigger_events": {event: {"paths": trigger.paths, "paths_ignore": trigger.paths_ignore, "branches": trigger.branches}
                           for event, trigger in lane.workflow.triggers.items()},
        "path_filters": lane.path_filters,
        "timeout_minutes": lane.timeout_minutes,
        "required_postgres_major": lane.job.required_pg_major,
        "postgres_major_error": lane.job.pg_major_error,
        "requires_5432": lane.requires_5432,
        "port_evidence": lane.port_evidence,
        "selection_reason": selection_reason,
    }


def _write_reports(worktree: Path, head: str, report: dict[str, Any]) -> tuple[Path, Path]:
    report_root = Path(__file__).resolve().parent.parent / "localci-reports"
    report_root.mkdir(parents=True, exist_ok=True)
    run_id = uuid.uuid4().hex[:10]
    base = report_root / f"localci-{head[:12] if head else 'unknown'}-{run_id}"
    json_path = base.with_suffix(".json")
    markdown_path = base.with_suffix(".md")
    json_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    lines = [
        f"# Local CI report for `{head or 'unknown HEAD'}`", "",
        f"- Worktree: `{worktree.resolve()}`",
        f"- Base: `{report.get('base', '')}`",
        f"- Changed files: {len(report.get('changed_files', []))}",
        f"- Selection: {report.get('selection_reason', '')}",
        f"- JSON: `{json_path}`", "",
    ]
    for lane in report.get("lanes", []):
        lines.extend([
            f"## {lane['lane']}", "",
            f"- Workflow/job: `{lane['workflow']}` / `{lane['job']}`",
            f"- Status: {lane.get('status', 'FAIL' if lane.get('exit_code') else 'PASS')}",
            f"- Classification: {lane.get('classification', 'none')}",
            f"- Required PostgreSQL major: {lane.get('required_postgres_major')}",
            f"- Required port 5432: {lane.get('requires_5432', False)}",
            f"- Timeout: {lane['timeout_minutes']} minutes",
            f"- Duration: {lane.get('duration_seconds', 0):.3f} seconds",
            f"- Exit code: {lane.get('exit_code')}",
            f"- Reason: {lane.get('reason', lane.get('error', 'none'))}",
        ])
        failures = lane.get("failing_test_names", [])
        lines.append("- Failing test names: " + (", ".join(f"`{name}`" for name in failures) if failures else "none identified"))
        for step in lane.get("steps", []):
            lines.extend(["", f"### {step['step']}", "", "```sh", step.get("command", ""), "```", ""])
            lines.append(f"- Status: {step.get('status', 'unknown')}; duration: {step.get('duration_seconds', 0):.3f} seconds; exit code: {step.get('exit_code')}")
            step_failures = step.get("failing_test_names", [])
            lines.append("- Failing test names: " + (", ".join(f"`{name}`" for name in step_failures) if step_failures else "none identified"))
        lines.append("")
    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    return json_path, markdown_path


def _port_is_free(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def _port_owner(port: int) -> str:
    inodes: set[str] = set()
    for table in (Path("/proc/net/tcp"), Path("/proc/net/tcp6")):
        try:
            lines = table.read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            fields = line.split()
            if len(fields) > 9 and fields[1].rsplit(":", 1)[-1].upper() == f"{port:04X}" and fields[3] == "0A":
                inodes.add(fields[9])
    if inodes:
        for proc in Path("/proc").glob("[0-9]*"):
            try:
                for fd in (proc / "fd").iterdir():
                    try:
                        target = os.readlink(fd)
                    except OSError:
                        continue
                    if target not in {f"socket:[{inode}]" for inode in inodes}:
                        continue
                    pid = int(proc.name)
                    comm = (proc / "comm").read_text(encoding="utf-8").strip()
                    cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace").strip()
                    user = pwd.getpwuid(proc.stat().st_uid).pw_name
                    return f"{comm} (pid {pid}, user {user}; {cmd or comm})"
            except (OSError, ValueError):
                continue
    clusters = subprocess.run(["pg_lsclusters", "--no-header"], capture_output=True, text=True)
    if clusters.returncode == 0:
        for row in clusters.stdout.splitlines():
            fields = row.split()
            if len(fields) < 6 or fields[2] != str(port):
                continue
            major, cluster, _, status, owner, data_dir = fields[:6]
            process_list = subprocess.run(["ps", "-eo", "pid=,user=,args="], capture_output=True, text=True)
            for process in process_list.stdout.splitlines():
                if data_dir in process and "postgres" in process:
                    return f"PostgreSQL {major}/{cluster} (owner {owner}; {process.strip()}; status {status})"
            return f"PostgreSQL {major}/{cluster} (owner {owner}; data directory {data_dir}; status {status})"
    try:
        result = subprocess.run(["ss", "-H", "-ltnp", f"sport = :{port}"], capture_output=True, text=True)
        if result.stdout.strip():
            return result.stdout.strip()
    except OSError:
        pass
    return f"listener process details unavailable on 127.0.0.1:{port}"


@contextmanager
def _port_lock(port: int) -> Iterator[None]:
    lock_dir = Path(__file__).resolve().parent / ".locks"
    lock_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = lock_dir / f"port-{port}.lock"
    with lock_path.open("a+") as stream:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _workflow_database_profile(lane: Lane) -> tuple[str, str, str | None, dict[str, str]]:
    service = lane.job.postgres_service_env
    service_user = service.get("POSTGRES_USER", "postgres").strip("'\"")
    service_db = service.get("POSTGRES_DB", "postgres").strip("'\"")
    service_password = service.get("POSTGRES_PASSWORD", "").strip("'\"") or None
    role_passwords: dict[str, str] = {}
    candidate_url: str | None = None
    for scope in [lane.job.env, *(step.env for step in lane.job.steps)]:
        for value in scope.values():
            if not value.lower().startswith(("postgresql://", "postgres://")):
                continue
            parsed = pgcluster.validate_database_url(value)
            user = unquote(parsed.username or "")
            password = unquote(parsed.password or "")
            if user:
                role_passwords[user] = password
                if candidate_url is None and parsed.path.strip("/") not in {"", "placeholder", "sec04a_disposable_codegen"}:
                    candidate_url = value
    if not service:
        service_db = "postgres"
        service_user = "postgres"
        if candidate_url:
            parsed = pgcluster.validate_database_url(candidate_url)
            service_user = unquote(parsed.username or "postgres")
            service_db = unquote(parsed.path.lstrip("/"))
    if service_user:
        role_passwords.setdefault(service_user, service_password or "")
    return service_db, service_user, service_password, role_passwords


def _workflow_steps(lane: Lane, worktree: Path, install_receipt=None) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    for index, step in enumerate(lane.job.steps):
        item: dict[str, Any] = {
            "name": step.name, "run": step.run, "uses": step.uses,
            "step_id": step.step_id, "condition": step.condition, "original_step": index,
        }
        if step.uses:
            action = step.uses.split("@", 1)[0].lower()
            if action == "actions/checkout":
                item["local_adapter"] = "the detached lane worktree is checked out at the requested workflow commit"
            elif action == "actions/setup-node":
                _check_setup_node_version(step.with_values, worktree, step.name)
                item["local_adapter"] = "the machine's Node.js matches the workflow version; npm caching is unnecessary locally"
            elif action == "actions/upload-artifact":
                item["local_adapter"] = "artifact files remain in this lane's worktree and RUNNER_TEMP"
            else:
                raise LaneError(f"unsupported workflow action {step.uses!r} in {lane.lane_id}:{step.name}")
            steps.append(item)
            continue
        if re.match(r"^(Install pinned PostgreSQL|Start an isolated loopback PostgreSQL)", step.name, re.IGNORECASE):
            _check_manual_postgres_provisioning(step)
            item["local_adapter"] = "the workflow's PostgreSQL provisioning was performed in this lane's fresh cluster"
        elif re.search(r"\b(?:pkill|killall)\b", step.run):
            item["lane_cleanup"] = True
        elif re.search(r"^Fetch main ref for the status-ledger landed-evidence gate$", step.name):
            item["local_adapter"] = "current origin/main is already available in the detached lane worktree"
        else:
            cwd = (worktree / (step.working_directory or lane.job.working_directory)).resolve() if (step.working_directory or lane.job.working_directory) else worktree.resolve()
            if cwd != worktree.resolve() and worktree.resolve() not in cwd.parents:
                raise LaneError(f"workflow working-directory escapes the worktree: {step.working_directory}")
            if not cwd.is_dir():
                raise LaneError(f"workflow working-directory does not exist: {cwd}")
            item.update({
                "cwd": str(cwd), "working_directory": step.working_directory or lane.job.working_directory,
                "step_env": step.env, "shell": step.shell,
            })
        item["original_step"] = index
        from lane_install_policy import adapt_step
        steps.extend(adapt_step(item, install_receipt))
    from lane_install_policy import validate_plan
    validate_plan(steps)
    return steps


def _installed_postgres_package_version(major: str) -> str:
    """Probe host metadata separately from workflow-plan validation."""
    result = subprocess.run(["dpkg-query", "-W", "-f=${Version}", f"postgresql-{major}"],
                            capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unavailable"


def _check_manual_postgres_provisioning(step: Step) -> None:
    pinned = re.search(r"postgresql-(\d+)=([0-9][^\s'\"]*)", step.run)
    if not pinned:
        return
    major, expected = pinned.groups()
    actual = _installed_postgres_package_version(major)
    if actual == "unavailable":
        try:
            from pg_provenance import activate
            actual = activate(expected)
        except (LaneError, OSError, ValueError, subprocess.SubprocessError):
            actual = "unavailable"
    if actual != expected:
        raise LaneError(f"{step.name} pins postgresql-{major}={expected}; local package is {actual}")


def _check_setup_node_version(inputs: dict[str, str], worktree: Path, step_name: str) -> None:
    requested = inputs.get("node-version", "").strip()
    version_file = inputs.get("node-version-file", "").strip()
    if version_file:
        version_path = (worktree / version_file).resolve()
        if worktree.resolve() not in version_path.parents:
            raise LaneError(f"setup-node version file escapes the worktree: {version_file}")
        if not version_path.is_file():
            raise LaneError(f"setup-node version file is missing: {version_file}")
        requested = version_path.read_text(encoding="utf-8").strip()
    if not requested:
        raise LaneError(f"setup-node has no node-version or node-version-file in step {step_name!r}")
    if requested.startswith("v"):
        requested = requested[1:]
    result = subprocess.run(["node", "--version"], capture_output=True, text=True)
    if result.returncode:
        raise LaneError(f"setup-node requires Node {requested}, but node --version failed: {result.stderr.strip()}")
    actual = result.stdout.strip().removeprefix("v")
    acceptable = requested == actual
    if re.fullmatch(r"\d+", requested):
        acceptable = actual.split(".", 1)[0] == requested
    elif re.fullmatch(r"\d+\.x", requested):
        acceptable = actual.split(".", 1)[0] == requested[:-2]
    if not acceptable:
        raise LaneError(f"setup-node requires Node {requested}; local runtime is {actual}")


def _run_in_lane_worktree(source: Path, head: str, lane: Lane, temp: Path,
                          heavy: Path, forced: bool, port: int,
                          manager: pgcluster.PgManager, service_user: str) -> dict[str, Any]:
    from lane_admission import require_admission
    require_admission()
    lane_worktree = temp / "worktree"
    install_receipt = json.loads((temp / "install.json").read_text())
    result: dict[str, Any] = {"lane": lane.lane_id, "workflow": lane.workflow.path.name,
                              "job": lane.job.job_id, "timeout_minutes": lane.timeout_minutes,
                              "forced": forced, "required_postgres_major": lane.job.required_pg_major,
                              "requires_5432": lane.requires_5432, "port_evidence": lane.port_evidence,
                              "database_names": [], "steps": [], "duration_seconds": 0.0,
                              "failing_test_names": []}
    service_db, _, _, _ = _workflow_database_profile(lane)
    current_dbs = manager._psql_query(manager._load_state(), "postgres", "SELECT datname FROM pg_database ORDER BY datname").splitlines()
    if service_db not in current_dbs:
        raise LaneError(f"workflow service database {service_db!r} was not created in its lane cluster")
    plan = {
        "timeout_minutes": lane.timeout_minutes, "temp_dir": str(temp),
        "worktree": str(lane_worktree), "head": head, "port": port,
        "service_user": service_user, "workflow_env": lane.workflow.env,
        "event_ref": os.environ.get("LOCALCI_EVENT_REF"),
        "runtime_env": install_receipt.get("runtime_env", {"npm_config_offline": "true"}),
        "job_env": lane.job.env, "steps": _workflow_steps(lane, lane_worktree, install_receipt),
    }
    metadata_path = temp / "result.json"
    start = time.monotonic()
    plan_path = temp / "plan.json"
    plan_path.write_text(json.dumps(plan))
    result["install_receipt"] = install_receipt
    result["exit_code"] = _exec_plan(plan_path, metadata_path)
    result["duration_seconds"] = round(time.monotonic() - start, 3)
    if metadata_path.exists():
        result.update(json.loads(metadata_path.read_text(encoding="utf-8")))
    result["status"] = "PASS" if result.get("exit_code") == 0 else "FAIL"
    result["classification"] = _failure_classification(result["exit_code"], result["steps"])
    dbs = manager._psql_query(manager._load_state(), "postgres", "SELECT datname FROM pg_database ORDER BY datname").splitlines()
    protected = {"postgres", "template0", "template1"}
    result["database_names"] = [name for name in dbs if name not in protected]
    return result


def _run_lane(lane: Lane, worktree: Path, head: str, heavy: Path, forced: bool) -> dict[str, Any]:
    from lane_admission import require_admission
    require_admission()
    ref = os.environ.get("LOCALCI_EVENT_REF")
    if ref and ref != "refs/heads/main" and any("${{ github.ref }}" in step.env.values() and "refs/heads/main" in step.run for step in lane.job.steps):
        return {"status": "NOT_RUN", "exit_code": None, "reason": f"main-dispatch guard rejects actual candidate ref {ref}", "classification": "RUNNER", "steps": []}
    owner = _port_owner(5432) if lane.requires_5432 and not _port_is_free(5432) else None
    if owner:
        from lane_netns import probe
        error = probe()
        if error:
            return dict(status='NOT_RUN', exit_code=None, classification='RUNNER', steps=[],
                        port_owner=owner, reason=f'host 5432 owned by {owner}; private netns unavailable: {error}')
    major = lane.job.required_pg_major
    if major is None:
        return {"status": "NOT_RUN", "exit_code": None,
                "reason": lane.job.pg_major_error or "workflow PostgreSQL major could not be determined",
                "classification": "RUNNER", "steps": []}
    missing = pgcluster.missing_pg_tools(major)
    if missing:
        return {"status": "NOT_RUN", "exit_code": None,
                "reason": f"major missing: PostgreSQL {major} local binaries unavailable ({', '.join(missing)})",
                "classification": "RUNNER", "steps": []}
    try:
        if major == 18 and not any('postgresql-18=' in step.run for step in lane.job.steps):
            if _installed_postgres_package_version('18') == 'unavailable':
                from pg_provenance import activate
                manifest_path = Path(os.environ.get('LOCALCI_PG_MANIFEST', str(Path.home() / 'sdk/pg18-root-r3/provenance.json')))
                manifest_version = json.loads(manifest_path.read_text())['version']
                activate(manifest_version, manifest_path)
        for step in lane.job.steps:
            _check_manual_postgres_provisioning(step)
    except (LaneError, OSError) as exc:
        return {"status": "NOT_RUN", "exit_code": None, "reason": str(exc), "classification": "RUNNER", "steps": []}
    temp = Path(tempfile.mkdtemp(prefix=f"localci-{lane.lane_id}-"))
    lane_worktree = temp / "worktree"
    added = False
    result = {}
    try:
        current = subprocess.run(['git', '-C', str(worktree), 'rev-parse', 'HEAD'], capture_output=True, text=True)
        if current.returncode or current.stdout.strip() != head:
            raise LaneError(f'source checkout does not match selected HEAD {head}')
        create = subprocess.run(['git', '-C', str(worktree), 'worktree', 'add', '--detach', str(lane_worktree), head], capture_output=True, text=True)
        if create.returncode:
            raise LaneError(f'could not create isolated lane worktree: {create.stderr}')
        added = True
        from lane_install_policy import install
        log_root = Path(__file__).resolve().parent.parent / 'localci-reports'
        log_root.mkdir(exist_ok=True)
        receipt = install(lane_worktree, log_root / f'install-{lane.lane_id}-{uuid.uuid4().hex[:10]}.log')
        (temp / 'install.json').write_text(json.dumps(receipt))
        if receipt['exit_code']:
            return dict(status='FAIL', exit_code=receipt['exit_code'], classification='RUNNER',
                        reason='lane dependency installation failed', install_receipt=receipt, steps=[])
        if owner:
            from lane_netns import run
            result = run(lane, lane_worktree, head, heavy, forced, owner)
        else:
            result = _run_prepared_lane(lane, lane_worktree, head, heavy, forced, temp)
        result.setdefault('install_receipt', receipt)
        return result
    except (LaneError, OSError, subprocess.SubprocessError) as exc:
        return dict(status='FAIL', exit_code=2, classification='RUNNER', reason=str(exc), steps=[])
    finally:
        if added and not result.get('preserved_runner_temp'):
            subprocess.run(['git', '-C', str(worktree), 'worktree', 'remove', '--force', str(lane_worktree)], capture_output=True, text=True)
        if not result.get('preserved_runner_temp'):
            shutil.rmtree(temp, ignore_errors=True)


def _failure_classification(exit_code, steps):
    if not exit_code:
        return None
    return 'RUNNER' if exit_code in {75, 76} or not steps else 'CANDIDATE'


def _run_prepared_lane(lane, worktree, head, heavy, forced, temp):
    from lane_admission import require_admission
    require_admission()
    major = lane.job.required_pg_major
    manager: pgcluster.PgManager | None = None
    cluster_started = False
    retain_temp = False
    result: dict[str, Any] = {
        "lane": lane.lane_id, "workflow": lane.workflow.path.name, "job": lane.job.job_id,
        "timeout_minutes": lane.timeout_minutes, "forced": forced,
        "required_postgres_major": major, "requires_5432": lane.requires_5432,
        "port_evidence": lane.port_evidence, "exit_code": 2, "duration_seconds": 0.0,
        "failing_test_names": [], "steps": [],
    }
    lock = _port_lock(5432) if lane.requires_5432 else nullcontext()
    try:
        with lock:
            if lane.requires_5432 and not _port_is_free(5432):
                owner = _port_owner(5432)
                result.update({"status": "NOT_RUN", "exit_code": None,
                               "reason": f"127.0.0.1:5432 is occupied by {owner}",
                               "port_owner": owner, "classification": "RUNNER"})
                return result
            manager = pgcluster.PgManager(major, temp / "postgres", 5432 if lane.requires_5432 else None)
            try:
                server_url = manager.up()
                cluster_started = True
            except pgcluster.PgError as exc:
                if lane.requires_5432 and not _port_is_free(5432):
                    owner = _port_owner(5432)
                    result.update({"status": "NOT_RUN", "exit_code": None,
                                   "reason": f"127.0.0.1:5432 became occupied by {owner}",
                                   "port_owner": owner, "classification": "RUNNER"})
                    return result
                raise exc
            result['cluster_proof'] = {
                'cluster_pid': int((manager.data / 'postmaster.pid').read_text().splitlines()[0]),
                'postgres_version_sql': manager._psql_query(manager._load_state(), 'postgres', 'SELECT version()'),
                'resolved_tools': {name: pgcluster.find_pg_tool(name, major) for name in ('initdb', 'pg_ctl', 'postgres', 'psql')},
                'extraction_root': os.environ.get('LOCALCI_PG_EXTRACT_ROOT'),
            }
            if os.environ.get("LOCALCI_IN_NETNS"):
                from lane_netns import listeners
                state = manager._load_state()
                result["namespace_proof"] = {"listeners_owned": listeners(), "cluster_state": state, "cluster_pid": int((manager.data / "postmaster.pid").read_text().splitlines()[0]),
                    "postgres_version_sql": manager._psql_query(state, "postgres", "SELECT version()") }
            port = urlsplit(server_url).port
            assert port is not None
            service_db, service_user, service_password, role_passwords = _workflow_database_profile(lane)
            for role, password in role_passwords.items():
                manager.create_workflow_role(role, password or None)
            manager.create_workflow_role(service_user, service_password)
            manager.create_workflow_database(service_db, service_user)
            result.update(_run_in_lane_worktree(worktree, head, lane, temp, heavy, forced, port, manager, service_user))
    except (LaneError, pgcluster.PgError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        result.update({"status": "FAIL", "error": str(exc),
                       "classification": "RUNNER"})
        print(f"[localci] lane {lane.lane_id} setup failed: {exc}", file=sys.stderr)
    finally:
        cleanup_errors: list[str] = []
        if manager is not None:
            try:
                if manager._is_running():
                    manager.cleanup_workflow_databases()
                    manager.down()
                cluster_started = False
            except (pgcluster.PgError, OSError, subprocess.SubprocessError) as exc:
                cleanup_errors.append(str(exc))
                retain_temp = manager._is_running()
        if cleanup_errors:
            result["cleanup_errors"] = cleanup_errors
            result["exit_code"] = result.get("exit_code") or 2
            result["status"] = "FAIL"
            result["classification"] = "runner gap: isolated lane cluster cleanup failed"
        if not retain_temp:
            shutil.rmtree(temp, ignore_errors=True)
        else:
            result["preserved_runner_temp"] = str(temp)
    if "status" not in result:
        result["status"] = "PASS" if result.get("exit_code") == 0 else "FAIL"
    return result


def _execute_lane(lane: Lane, worktree: Path, head: str, pg_script: Path,
                  heavy: Path, forced: bool, cluster_error: str | None = None) -> dict[str, Any]:
    del pg_script  # Lane clusters use explicit per-run roots and never touch shared clusters.
    if cluster_error:
        return {"status": "FAIL", "exit_code": 2, "classification": "RUNNER",
                "error": cluster_error, "steps": []}
    return _run_lane(lane, worktree, head, heavy, forced)
