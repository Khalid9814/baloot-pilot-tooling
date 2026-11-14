#!/usr/bin/env python3
"""Workflow step environment and subprocess runtime for local lanes."""

from __future__ import annotations

import json
import os
import re
import selectors
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from lane_workflow import EXPR, FAIL_LINE, Lane, LaneError, Step


def _resolve_expressions(value: str, raw_env: dict[str, str], worktree: Path, temp: Path,
                         head: str, step_outputs: dict[str, dict[str, str]] | None = None,
                         event_name: str = "workflow_dispatch", event_ref: str | None = None) -> str:
    resolving: set[str] = set()
    step_outputs = step_outputs or {}

    def resolve_var(name: str) -> str:
        if name in resolving:
            raise LaneError(f"cyclic workflow env reference: {name}")
        resolving.add(name)
        result = replace(raw_env.get(name, ""))
        resolving.remove(name)
        return result

    def expression(match: re.Match[str]) -> str:
        expr = match.group(1).strip()
        if expr.startswith("env."):
            return resolve_var(expr[4:].strip())
        if expr in {"github.sha", "github.event.pull_request.head.sha", "github.event.pull_request.head.sha || github.sha"}:
            return head
        if expr == "needs.resolve-007g-target.result":
            return "success"
        if expr == "needs.resolve-007g-target.outputs.target_sha":
            return head
        if expr == "needs.resolve-007g-target.outputs.run_smoke":
            return "true"
        if expr == "runner.temp":
            return str(temp)
        if expr == "github.workspace":
            return str(worktree)
        if expr in {"inputs.expected_sha", "github.event.inputs.expected_sha"}:
            return head
        if expr == "github.ref":
            if event_ref is not None:
                return event_ref
            from lane_context import event_ref as resolve_ref
            return resolve_ref(worktree, head)
        if expr == "github.event_name":
            return event_name
        if expr == "github.repository":
            return "localci/local"
        if expr in {"runner.os", "runner.arch"}:
            return "Linux" if expr == "runner.os" else "X64"
        output = re.fullmatch(r"steps\.([A-Za-z0-9_-]+)\.outputs\.([A-Za-z0-9_-]+)", expr)
        if output:
            return step_outputs.get(output.group(1), {}).get(output.group(2), "")
        if expr.startswith("secrets."):
            return ""
        raise LaneError(f"unsupported GitHub expression in workflow env: ${{{{ {expr} }}}}")

    def replace(source: str) -> str:
        previous = source
        for _ in range(8):
            current = EXPR.sub(expression, previous)
            if current == previous:
                return current
            previous = current
        if EXPR.search(previous):
            raise LaneError("workflow env expression expansion did not converge")
        return previous

    return replace(value)


def _remap_database_url(value: str, port: int) -> str:
    from pgcluster import validate_database_url

    parsed = validate_database_url(value)
    userinfo = parsed.netloc.rsplit("@", 1)[0] + "@" if "@" in parsed.netloc else ""
    return urlunsplit((parsed.scheme, f"{userinfo}127.0.0.1:{port}", parsed.path, parsed.query, parsed.fragment))


def _step_env_scopes(workflow_env: dict[str, str], job_env: dict[str, str], step: Step,
                     worktree: Path, temp: Path, head: str, port: int | None = None,
                     service_user: str | None = None, persisted_env: dict[str, str] | None = None,
                     step_outputs: dict[str, dict[str, str]] | None = None,
                     output_path: Path | None = None, event_ref: str | None = None) -> dict[str, str]:
    """Build one step's environment from workflow, job, and that step only."""
    raw = dict(workflow_env)
    raw.update(job_env)
    raw.update(step.env)
    env = os.environ.copy()
    env.update(persisted_env or {})
    for key in list(env):
        lowered = key.lower()
        if key.startswith("PG") or lowered == "database_url" or lowered.endswith(("_database_url", "_pg_url")):
            env.pop(key, None)
    for key, value in raw.items():
        resolved = _resolve_expressions(value, raw, worktree, temp, head, step_outputs, event_ref=event_ref)
        if port is not None and resolved.lower().startswith(("postgresql://", "postgres://")):
            resolved = _remap_database_url(resolved, port)
        env[key] = resolved
    env.update({
        "TZ": "UTC",
        "CI": "true",
        "GITHUB_SHA": head,
        "GITHUB_WORKSPACE": str(worktree),
        "GITHUB_EVENT_NAME": "workflow_dispatch",
        "RUNNER_TEMP": str(temp),
        "GITHUB_OUTPUT": str(output_path or (temp / "github-output.txt")),
        "GITHUB_ENV": str(temp / "github-env.txt"),
        "GITHUB_STEP_SUMMARY": str(temp / "github-summary.md"),
    })
    if event_ref is not None:
        env["GITHUB_REF"] = event_ref
    if port is not None:
        env["PGHOST"] = "127.0.0.1"
        env["PGPORT"] = str(port)
        if service_user and "PGUSER" not in raw:
            env["PGUSER"] = service_user
    return env


def _step_env(lane: Lane, step: Step, worktree: Path, temp: Path, head: str,
              port: int | None = None, service_user: str | None = None,
              persisted_env: dict[str, str] | None = None,
              step_outputs: dict[str, dict[str, str]] | None = None) -> dict[str, str]:
    return _step_env_scopes(lane.workflow.env, lane.job.env, step, worktree, temp, head,
                            port, service_user, persisted_env, step_outputs)


def _safe_working_directory(worktree: Path, value: str | None) -> Path:
    cwd = (worktree / value).resolve() if value else worktree.resolve()
    if cwd != worktree.resolve() and worktree.resolve() not in cwd.parents:
        raise LaneError(f"workflow working-directory escapes the worktree: {value}")
    if not cwd.is_dir():
        raise LaneError(f"workflow working-directory does not exist: {cwd}")
    return cwd


def _remap_client_ports(command: str, port: int) -> str:
    if port == 5432:
        return command
    command = re.sub(r"\bPGPORT=(?:'5432'|\"5432\"|5432)(?!\d)", f"PGPORT={port}", command)
    assignment = re.compile(
        r"((?:[A-Z][A-Z0-9_]*DATABASE_URL|DATABASE_URL)\s*=\s*['\"]?"
        r"postgres(?:ql)?://[^\s'\"]+?@(?:127\.0\.0\.1|localhost):)5432\b"
    )
    command = assignment.sub(rf"\g<1>{port}", command)
    lines = []
    for line in command.splitlines(keepends=True):
        if re.search(r"\b(?:psql|pg_isready)\b", line):
            line = re.sub(r"(?<=\s-p\s)5432\b", str(port), line)
        lines.append(line)
    return "".join(lines)


def _failure_names(output: str, temp: Path) -> list[str]:
    names: set[str] = set()
    for line in output.splitlines():
        match = FAIL_LINE.match(line)
        if match:
            name = match.group(1).strip(" :")
            if name and not name.lower().startswith(("test files", "tests ", "failed")):
                names.add(name)

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            assertions = value.get("assertionResults")
            if isinstance(assertions, list):
                for item in assertions:
                    if isinstance(item, dict) and str(item.get("status", "")).lower() in {"failed", "fail"}:
                        title = item.get("fullName") or " ".join(item.get("ancestorTitles", []) + [item.get("title", "")]).strip()
                        if title:
                            names.add(str(title))
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    if temp.exists():
        for path in temp.rglob("*.json"):
            try:
                visit(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
    return sorted(names)


def _shell_argv(shell: str | None, command: str) -> list[str]:
    if shell and shell.strip().lower() in {"bash", "bash -e {0}"}:
        return ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", command]
    if shell and shell.strip().lower() == "sh":
        return ["sh", "-e", "-c", command]
    return ["bash", "--noprofile", "--norc", "-e", "-c", command]


def _exec_command(command: str, cwd: Path, env: dict[str, str], deadline: float,
                  shell: str | None = None) -> tuple[int, float, bool, str, int]:
    started = time.monotonic()
    process = subprocess.Popen(
        _shell_argv(shell, command), cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True, bufsize=0,
    )
    assert process.stdout is not None
    fd = process.stdout.fileno()
    os.set_blocking(fd, False)
    selector = selectors.DefaultSelector()
    selector.register(fd, selectors.EVENT_READ)
    chunks: list[bytes] = []
    timed_out = False
    open_pipe = True
    while open_pipe or process.poll() is None:
        remaining = deadline - time.monotonic()
        if remaining <= 0 and process.poll() is None:
            timed_out = True
            try:
                _signal_owned_group(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    _signal_owned_group(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
        events = selector.select(timeout=max(0.05, min(0.5, remaining)) if remaining > 0 else 0.05) if open_pipe else []
        for key, _ in events:
            try:
                chunk = os.read(key.fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                open_pipe = False
                selector.unregister(key.fd)
                break
            chunks.append(chunk)
            sys.stdout.buffer.write(chunk)
            sys.stdout.buffer.flush()
        if process.poll() is not None and open_pipe and not events:
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                open_pipe = False
                selector.unregister(fd)
            else:
                chunks.append(chunk)
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
    selector.close()
    process.stdout.close()
    returncode = process.returncode if process.returncode is not None else 1
    if timed_out:
        returncode = 124
    output = b"".join(chunks).decode("utf-8", "replace")
    return returncode, time.monotonic() - started, timed_out, output, process.pid


def _read_github_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    values: dict[str, str] = {}
    index = 0
    while index < len(lines):
        line = lines[index]
        if "<<" in line:
            key, marker = line.split("<<", 1)
            index += 1
            body: list[str] = []
            while index < len(lines) and lines[index] != marker:
                body.append(lines[index])
                index += 1
            values[key] = "\n".join(body)
        elif "=" in line:
            key, value = line.split("=", 1)
            values[key] = value
        index += 1
    return values


def _validate_condition(condition):
    if condition is None:
        return
    value = condition.strip().removeprefix('${{').removesuffix('}}').strip()
    if value in {'always()', 'success()', 'failure()'}:
        return
    if re.fullmatch(r"always\(\) && steps\.[A-Za-z0-9_-]+\.outcome == 'success'", value):
        return
    raise LaneError(f'unsupported workflow condition: {condition!r}')


def _step_should_run(condition: str | None, previous_exit: int, outcomes=None) -> bool:
    _validate_condition(condition)
    if condition is None:
        return previous_exit == 0
    value = condition.strip().removeprefix('${{').removesuffix('}}').strip()
    match = re.fullmatch(r"always\(\) && steps\.([A-Za-z0-9_-]+)\.outcome == 'success'", value)
    if match:
        return (outcomes or {}).get(match[1]) == 'success'
    if value == 'always()':
        return True
    return previous_exit != 0 if value == 'failure()' else previous_exit == 0


def _process_group_members(pgid: int) -> list[int]:
    members: list[int] = []
    for entry in Path("/proc").glob("[0-9]*/stat"):
        try:
            raw = entry.read_text(encoding="utf-8")
            tail = raw[raw.rfind(")") + 2:].split()
            if len(tail) > 2 and int(tail[2]) == pgid:
                members.append(int(entry.parent.name))
        except (OSError, ValueError):
            continue
    return members


def _signal_owned_group(pgid: int, sig: int) -> None:
    members = _process_group_members(pgid)
    if members:
        print(f"[localci] signal {sig} exact owned PIDs {members}", flush=True)
    for pid in members:
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            pass


def _cleanup_lane_process_groups(pids: list[int]) -> None:
    for pgid in pids:
        _signal_owned_group(pgid, signal.SIGTERM)
    time.sleep(0.1)
    for pgid in pids:
        _signal_owned_group(pgid, signal.SIGKILL)


def _exec_plan(plan_path: Path, metadata_path: Path) -> int:
    from lane_admission import require_admission
    require_admission()
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    temp = Path(plan["temp_dir"])
    worktree = Path(plan["worktree"])
    deadline = time.monotonic() + int(plan["timeout_minutes"]) * 60
    outputs: dict[str, dict[str, str]] = {}
    persisted_env: dict[str, str] = {}
    process_groups: list[int] = []
    step_results: list[dict[str, Any]] = []
    lane_exit = 0
    chains: dict[Any, dict[str, Any]] = {}
    outcomes = {}
    try:
        for step_index, item in enumerate(plan["steps"], 1):
            if step_results:
                previous = plan['steps'][step_index-2]
                if previous.get('step_id') and ('chain_id' not in previous or previous.get('chain_last') or step_results[-1]['exit_code']):
                    outcomes[previous['step_id']] = ('success' if step_results[-1]['exit_code'] == 0 else
                                                     'skipped' if step_results[-1]['exit_code'] is None else 'failure')
            name = item["name"]
            command = item.get("run", "")
            chain = None
            if 'chain_id' in item:
                key = item['chain_id']
                if key not in chains:
                    chains[key] = dict(allowed=_step_should_run(item.get('condition'), lane_exit, outcomes),
                                       failed=False, env=None, outputs=dict(outputs),
                                       persisted_env=dict(persisted_env),
                                       output_path=temp / f'github-output-{step_index}.txt')
                chain = chains[key]
            should_run = (chain['allowed'] and not chain['failed']) if chain else _step_should_run(item.get('condition'), lane_exit, outcomes)
            if not should_run:
                step_results.append({"step": name, "command": command, "duration_seconds": 0.0,
                                     "exit_code": None, "status": "skipped by chain failure/condition" if chain else "skipped by workflow condition",
                                     "failing_test_names": [], "env_keys": []})
                continue
            if item.get("uses"):
                step_results.append({"step": name, "command": f"uses: {item['uses']}", "duration_seconds": 0.0,
                                     "exit_code": 0, "status": "satisfied by the local worktree/runtime",
                                     "failing_test_names": [], "env_keys": []})
                continue
            if item.get("local_adapter"):
                step_results.append({"step": name, "command": command, "duration_seconds": 0.0,
                                     "exit_code": 0, "status": item["local_adapter"],
                                     "failing_test_names": [], "env_keys": []})
                continue
            if item.get("lane_cleanup"):
                _cleanup_lane_process_groups(process_groups)
                step_results.append({"step": name, "command": command, "duration_seconds": 0.0,
                                     "exit_code": 0, "status": "cleaned only child process groups launched by this lane",
                                     "failing_test_names": [], "env_keys": []})
                continue
            step = Step(name=name, run=command, env=item.get("step_env", {}),
                        working_directory=item.get("working_directory"), shell=item.get("shell"),
                        step_id=item.get("step_id"), condition=item.get("condition"))
            output_path = chain["output_path"] if chain else temp / f"github-output-{step_index}.txt"
            env = _step_env_scopes(plan["workflow_env"], plan["job_env"], step, worktree, temp,
                                   plan["head"], plan["port"], plan.get("service_user"),
                                   chain["persisted_env"] if chain else persisted_env,
                                   chain["outputs"] if chain else outputs, output_path, plan.get("event_ref"))
            env.update(plan.get("runtime_env", {}))
            if chain:
                if chain["env"] is None:
                    chain["env"] = env
                env = chain["env"]
            command = _resolve_expressions(command, {**plan["workflow_env"], **plan["job_env"], **step.env},
                                           worktree, temp, plan["head"], chain["outputs"] if chain else outputs, event_ref=plan.get("event_ref"))
            command = _remap_client_ports(command, int(plan["port"]))
            cwd = Path(item["cwd"])
            print(f"\n[localci] {name} (workflow timeout: {plan['timeout_minutes']} minutes)", flush=True)
            print(f"[localci] command: {command}", flush=True)
            exit_code, duration, timed_out, output, pgid = _exec_command(command, cwd, env, deadline, item.get("shell"))
            process_groups.append(pgid)
            step_results.append({
                "step": name, "command": command, "duration_seconds": round(duration, 3),
                "exit_code": exit_code, "timed_out": timed_out,
                "status": "PASS" if exit_code == 0 else "FAIL",
                "failing_test_names": _failure_names(output, temp), "env_keys": sorted(env),
            })
            if chain and exit_code:
                chain['failed'] = True
            if not chain or item.get('chain_last') or exit_code:
                persisted_env.update(_read_github_file(temp / "github-env.txt"))
            if item.get("step_id") and (not chain or item.get("chain_last") or exit_code):
                outputs[item["step_id"]] = _read_github_file(output_path)
            if exit_code and lane_exit == 0:
                lane_exit = exit_code
    finally:
        _cleanup_lane_process_groups(process_groups)

    for row, item in zip(step_results, plan['steps']):
        for key in ('install_evidence', 'command_rewrites', 'vitest_policy', 'chain_id', 'chain_index'):
            if key in item:
                row[key] = item[key]

    metadata = {
        "duration_seconds": round(sum(row["duration_seconds"] for row in step_results), 3),
        "exit_code": lane_exit,
        "timed_out": any(row.get("timed_out", False) for row in step_results),
        "steps": step_results,
        "failing_test_names": _failure_names("", temp),
    }
    metadata_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
    return lane_exit


def _run_through_heavy(heavy: Path, plan: dict[str, Any], worktree: Path, metadata_path: Path) -> int:
    plan_path = metadata_path.with_suffix(".plan.json")
    plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    os.chmod(plan_path, 0o600)
    process = subprocess.Popen(
        [str(heavy), sys.executable, str(Path(__file__).resolve().with_name("lanes.py")),
         "_exec", str(plan_path), str(metadata_path)],
        cwd=worktree, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1,
    )
    assert process.stdout is not None
    for line in process.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
    return process.wait()
