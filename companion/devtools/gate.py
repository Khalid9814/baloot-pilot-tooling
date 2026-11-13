#!/usr/bin/env python3
"""Discover and run the repository's local verification gate."""

from __future__ import annotations

import argparse
import contextlib
import json
import tempfile
import yaml
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from common import PackageManifest, WorkflowStep, governance_steps, package_manifests, repository_root, verifier_files
from gate_workflow_inputs import workflow_test_inputs
from gate_dart_inputs import dart_test_specs
from mainsync import gate_commands, trailer_cli
from workflow_composites import has_local_uses, resolve_workflow
from gate_test_inputs import (
    SOURCE_SUFFIXES, SEVEN_G_SMOKE, SEVEN_G_NOT_RUN_REASON, resolve_relative_import, imported_paths,
    is_node_test_file, discover_node_test_files, vitest_import_coverage, workflow_test_coverage,
    affected_node_tests, affected_007g_smoke, git_changed_files, docs_only_changed_paths,
)

FAILURE_RE = re.compile(r"^\s*(?:[✖×]|FAIL(?:\s|:)|AssertionError\b|Error:)|ERR_[A-Z0-9_]+", re.I)

@dataclass
class CommandSpec:
    label: str
    display: str
    argv: list[str] | None = None
    shell_command: str | None = None
    cwd: Path | None = None
    env: dict[str, str] = field(default_factory=dict)
    unavailable: str | None = None
    not_run: str | None = None
    not_applicable: str | None = None
    cache_safe: bool = False  # Only explicitly proved read-only, pinned invocations.
    repository: Path | None = None
    executable_classification: dict | None = None
    executable_inputs: tuple[str, ...] = ()  # Complete verified direct workflow invocation, before trusted resource wrapping.
    node_test_files: tuple[Path, ...] = ()  # Proven direct invocation; reusable only after a real successful run.

@dataclass
class CommandResult:
    spec: CommandSpec
    exit_code: int | None
    duration: float
    output: str
    failures: dict | None = None
    full_output: str | None = None

def package_prefix(repo: Path, manifest: PackageManifest) -> list[str]:
    relative = manifest.path.parent.relative_to(repo).as_posix()
    if relative == ".":
        return ["npm", "run"]
    return ["npm", "--prefix", relative, "run"]

def script_spec(repo: Path, manifest: PackageManifest, name: str, label: str | None = None) -> CommandSpec:
    argv = [*package_prefix(repo, manifest), name]
    return CommandSpec(
        label=label or f"{manifest.path.relative_to(repo)} script {name}",
        display=shlex.join(argv),
        argv=argv,
        cwd=repo,
    )

def direct_node_tests(command: str, cwd: Path, repo: Path, env=None) -> tuple[Path, ...]:
    try:tokens=shlex.split(command)
    except ValueError:return ()
    # Startup hooks and per-step environments can replace the runner itself.
    if env or any(k in os.environ for k in ('BASH_ENV','ENV','NODE_OPTIONS','NODE_PATH','SHELLOPTS','BASHOPTS')) or any(k.startswith('BASH_FUNC_') and k not in {'BASH_FUNC_gh%%','BASH_FUNC__gh_call%%','BASH_FUNC__gh_state_from_snapshot%%'} for k in os.environ):return ()
    if tokens[:2]!=['node','--test'] or len(tokens)<3 or shlex.join(tokens)!=command.strip():return ()
    paths=tuple((cwd/name).resolve() for name in tokens[2:])
    return paths if all(p.is_relative_to(repo.resolve()) and p.is_file() and is_node_test_file(p) for p in paths) else ()

def missing_spec(label: str, detail: str) -> CommandSpec:
    return CommandSpec(label=label, display=f"REQUIRED LANE UNAVAILABLE: {detail}", unavailable=detail)

def append_unique(specs: list[CommandSpec], spec: CommandSpec) -> None:
    key = (spec.display, str(spec.cwd), tuple(sorted(spec.env.items())))
    if not any((item.display, str(item.cwd), tuple(sorted(item.env.items()))) == key for item in specs):
        specs.append(spec)

def scripts_named(manifests: list[PackageManifest], predicate) -> list[tuple[PackageManifest, str]]:
    found: list[tuple[PackageManifest, str]] = []
    for manifest in manifests:
        for name in manifest.scripts:
            if predicate(name):
                found.append((manifest, name))
    return found

def discover_package_checks(repo: Path, manifests: list[PackageManifest]) -> tuple[list[CommandSpec], list[str]]:
    specs: list[CommandSpec] = []
    problems: list[str] = []

    lint = scripts_named(manifests, lambda name: name == "lint")
    if not lint:
        specs.append(missing_spec("lint", "no lint script was found in root/apps/api/packages package.json"))
    for manifest, name in lint:
        append_unique(specs, script_spec(repo, manifest, name, "lint"))

    file_size_verify = scripts_named(manifests, lambda name: name.startswith("verify:") and "file-size" in name)
    file_size_tests = scripts_named(manifests, lambda name: name.startswith("test:") and "file-size" in name)
    if not file_size_verify:
        specs.append(missing_spec("file-size budget", "no verify:*file-size* package script was found"))
    for manifest, name in [*file_size_verify, *file_size_tests]:
        append_unique(specs, script_spec(repo, manifest, name, f"file-size: {name}"))

    import_scripts = scripts_named(
        manifests,
        lambda name: name.startswith(("verify:", "test:")) and "import-boundar" in name,
    )
    if not any(name.startswith("verify:") for _, name in import_scripts):
        specs.append(missing_spec("import boundaries", "no verify:*import-boundar* package script was found"))
    for manifest, name in import_scripts:
        append_unique(specs, script_spec(repo, manifest, name, f"import-boundary: {name}"))

    typechecks = scripts_named(manifests, lambda name: name == "typecheck:specs")
    if not typechecks:
        specs.append(missing_spec("typecheck:specs", "no typecheck:specs package script was found"))
    for manifest, name in typechecks:
        spec = script_spec(repo, manifest, name, "typecheck:specs")
        spec.env["DATABASE_URL"] = "postgresql://user:pass@127.0.0.1:1/baloot?schema=public"
        append_unique(specs, spec)

    protocol_checks = scripts_named(manifests, lambda name: "game-protocol-contract-index" in name)
    if not any(name.startswith("verify:") for _, name in protocol_checks):
        specs.append(missing_spec("game-protocol contract index", "no verify:*game-protocol-contract-index* package script was found"))
    for manifest, name in protocol_checks:
        append_unique(specs, script_spec(repo, manifest, name, f"game-protocol contract index: {name}"))

    return specs, problems

def workflow_specs(
    repo: Path,
    workflow_path: Path,
    steps: list[WorkflowStep],
    base_sha: str,
    head_sha: str,
    heavy_script: Path,
) -> list[CommandSpec]:
    specs: list[CommandSpec] = []
    if not workflow_path.is_file():
        return [missing_spec("governance validators", f"missing workflow {workflow_path}")]
    if not steps:
        return [missing_spec("governance validators", "no run steps were found in governance-validators or game-protocol-contract-index")]

    try:
        source = workflow_path.read_text(encoding='utf-8')
        document = (resolve_workflow(repo, workflow_path.relative_to(repo))['workflow']
                    if has_local_uses(source) else yaml.safe_load(source))
        if not isinstance(document, dict) or not isinstance(document.get('jobs'), dict):
            raise ValueError('workflow jobs missing')
    except (OSError, ValueError, yaml.YAMLError, subprocess.SubprocessError) as exc:
        return [missing_spec('governance workflow properties', str(exc))]

    for step in steps:
        if step.command.startswith("__UNAVAILABLE__:"):
            specs.append(missing_spec("governance workflow step", step.command.partition(":")[2].strip()))
            continue
        try:
            job = document['jobs'][step.job]
            # The legacy reader retains quotes/comments in scalar names. Parse
            # that scalar with the same YAML library, never infer execution data.
            effective_name = yaml.safe_load(step.name)
            names = (step.name, effective_name) if isinstance(effective_name, str) else (step.name,)
            matches = [item for item in job['steps'] if isinstance(item, dict)
                       and item.get('name', 'unnamed step') in names
                       and isinstance(item.get('run'), str) and item['run'].strip() == step.command.strip()]
            if len(matches) != 1:
                raise ValueError('run step properties missing or ambiguous: ' + step.name)
            item = matches[0]
            env = {}
            defaults = {}
            for scope in (document, job, item):
                values = scope.get('env', {})
                if not isinstance(values, dict):
                    raise ValueError('unsupported workflow env')
                for key, value in values.items():
                    resolved = {
                        '${{ github.event.pull_request.base.sha }}': base_sha,
                        '${{ github.event.pull_request.head.sha }}': head_sha,
                    }
                    if isinstance(value, str) and value.strip() in resolved:
                        value = resolved[value.strip()]
                        if not re.fullmatch(r'[0-9a-f]{40}', value):
                            raise ValueError('missing captured workflow SHA')
                    if not isinstance(key, str) or not isinstance(value, (str, int, float, bool)) or '${{' in str(value):
                        raise ValueError('unsupported dynamic workflow env')
                    env[key] = str(value).lower() if isinstance(value, bool) else str(value)
                    if unsafe_database_override(key, env[key]):
                        raise ValueError('database environment requires the disposable-database lane: ' + key)
                settings = scope.get('defaults', {})
                if not isinstance(settings, dict) or not isinstance(settings.get('run', {}), dict):
                    raise ValueError('unsupported workflow defaults')
                defaults.update(settings.get('run', {}))
            defaults.update({key: item[key] for key in ('working-directory', 'shell') if key in item})
            shell = defaults.get('shell', 'bash')
            shells = {'bash': ['/bin/bash', '--noprofile', '--norc', '-e', '-o', 'pipefail', '-c'],
                      'sh': ['/bin/sh', '-e', '-c']}
            if shell not in shells:
                raise ValueError('unsupported workflow shell: ' + str(shell))
            directory = defaults.get('working-directory', '.')
            if not isinstance(directory, str) or '${{' in directory:
                raise ValueError('unsupported dynamic working-directory')
            cwd = (repo / directory).resolve()
            if not cwd.is_relative_to(repo.resolve()) or not cwd.is_dir():
                raise ValueError('working-directory missing or outside repository')
            if '${{' in step.command:
                raise ValueError('unresolved expression in workflow command')
            if "$GITHUB_OUTPUT" in step.command:
                env["GITHUB_OUTPUT"] = os.devnull
            if "LEGAL_CONSENT_BASE_SHA" in step.command or "LEGAL_CONSENT_HEAD_SHA" in step.command:
                env["LEGAL_CONSENT_BASE_SHA"] = base_sha
                env["LEGAL_CONSENT_HEAD_SHA"] = head_sha
            argv = [*shells[shell], step.command]
            if "mutation test" in step.name.lower() and "--test" in step.command:
                argv = [str(heavy_script), *argv]
            from workflow_classification import classify
            specs.append(CommandSpec(executable_classification=classify(step.command,cwd,repo,env,heavy_script),label=f"governance workflow · {step.job} · {step.name}",
                                     display=shlex.join(argv), argv=argv, cwd=cwd, env=env,
                                     executable_inputs=tuple(shlex.split(step.command)) if direct_node_tests(step.command,cwd,repo,env) else (),
                                     node_test_files=direct_node_tests(step.command,cwd,repo,env)))
        except (KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
            specs.append(missing_spec('governance workflow step ' + step.name, str(exc)))

    return specs


def add_test_specs(
    repo: Path,
    manifests: list[PackageManifest],
    changed: list[str],
    full: bool,
    heavy_script: Path,
    workflow_covered: set[Path] | None = None,
) -> list[CommandSpec]:
    specs: list[CommandSpec] = []
    specs.extend(CommandSpec(**spec) for spec in dart_test_specs(repo, changed))
    if full:
        suites = scripts_named(manifests, lambda name: name == "test" or name.startswith("test:"))
        if not suites:
            return [missing_spec("full suites", "no test or test:* package scripts were found")]
        for manifest, name in suites:
            argv = [*package_prefix(repo, manifest), name]
            is_api = manifest.path.parent == repo / "apps" / "api" and name == "test"
            if is_api:
                argv.extend(["--", "--maxWorkers=2"])
            # Full suites share the machine's two-slot limiter; scoped affected tests do not.
            argv = [str(heavy_script), *argv]
            append_unique(
                specs,
                CommandSpec(
                    label=f"full suite: {manifest.path.relative_to(repo)} · {name}",
                    display=shlex.join(argv),
                    argv=argv,
                    cwd=repo,
                ),
            )
        return specs

    source_files = [
        Path(name)
        for name in changed
        if Path(name).suffix.lower() in SOURCE_SUFFIXES
        and not Path(name).is_absolute()
        and ".." not in Path(name).parts
    ]
    covered = {path.resolve() for path in (workflow_covered or set())}
    node_tests = affected_node_tests(repo, changed, covered)
    try:
        workflow_tests, workflow_checks = workflow_test_inputs(repo, changed)
    except (OSError, ValueError, SyntaxError, subprocess.SubprocessError) as exc:
        # Lesson 141: an absent composite resolver is explicitly unavailable locally; other errors refuse.
        if 'composite resolver is missing' in str(exc) and not (repo / 'scripts/ci/workflow-composite-steps.mjs').exists():
            workflow_tests, workflow_checks = set(), []
            specs.append(CommandSpec(label='affected workflow tests: NOT AVAILABLE LOCALLY (no scripts/ci/workflow-composite-steps.mjs in this repository; GitHub CI authoritative, lesson 141)',
                                     display='true', argv=['true'], cwd=repo))
        else:
            return [missing_spec('affected workflow tests', str(exc))]
    node_tests.update(workflow_tests)
    specs.extend(CommandSpec(**check) for check in workflow_checks)
    direct_node_tests = {((repo / name).resolve()) for name in changed if is_node_test_file(repo / name)}
    source_files = [path for path in source_files if (repo / path).resolve() not in direct_node_tests]
    vitest_covered = vitest_import_coverage(repo)
    source_files = [
        path
        for path in source_files
        if not (
            path.suffix.lower() in {".js", ".jsx", ".mjs", ".cjs"}
            and (repo / path).resolve() in covered
            and (repo / path).resolve() not in vitest_covered
        )
    ]

    if node_tests:
        specs.append(
            CommandSpec(
                label="affected node:test tests",
                display=shlex.join(["node", "--test", *[path.relative_to(repo).as_posix() for path in sorted(node_tests)]]),
                argv=["node", "--test", *[path.relative_to(repo).as_posix() for path in sorted(node_tests)]],
                cwd=repo,
            )
        )
    if not source_files:
        if specs:
            return specs
        if any(((repo / name).resolve()) in covered for name in changed):
            return []
        return [missing_spec("affected tests", "no affected test inputs were selected; refusing to pass without tests")]

    api_manifest = next(
        (manifest for manifest in manifests if manifest.path.parent == repo / "apps" / "api"),
        None,
    )
    if api_manifest is None:
        return [missing_spec("affected tests", "apps/api/package.json was not discovered to provide Vitest")]
    vitest_cli = api_manifest.path.parent / "node_modules" / "vitest" / "vitest.mjs"

    package_roots: list[tuple[tuple[str, ...], PackageManifest]] = []
    for manifest in manifests:
        try:
            package_relative = manifest.path.parent.relative_to(repo)
        except ValueError:
            continue
        package_parts = () if package_relative == Path(".") else package_relative.parts
        package_roots.append((package_parts, manifest))

    grouped: dict[Path, tuple[PackageManifest, list[str]]] = {}
    unowned: list[str] = []
    for source_file in source_files:
        owners = [
            (package_parts, manifest)
            for package_parts, manifest in package_roots
            if source_file.parts[: len(package_parts)] == package_parts
        ]
        if not owners:
            unowned.append(source_file.as_posix())
            continue

        package_parts, manifest = max(owners, key=lambda item: len(item[0]))
        relative_file = (
            source_file.relative_to(Path(*package_parts))
            if package_parts
            else source_file
        )
        package_dir = manifest.path.parent
        if package_dir not in grouped:
            grouped[package_dir] = (manifest, [])
        grouped[package_dir][1].append(relative_file.as_posix())

    node_test_paths = discover_node_test_files(repo) | node_tests | direct_node_tests
    smoke_affected = affected_007g_smoke(repo, changed)
    for package_dir, (manifest, package_files) in sorted(
        grouped.items(), key=lambda item: item[0].as_posix()
    ):
        argv = ["node", str(vitest_cli), "related", *package_files]
        excluded = {
            path.relative_to(package_dir).as_posix()
            for path in node_test_paths
            if path.is_relative_to(package_dir)
        }
        if smoke_affected and (repo / SEVEN_G_SMOKE).is_relative_to(package_dir):
            excluded.add((repo / SEVEN_G_SMOKE).relative_to(package_dir).as_posix())
        for path in sorted(excluded):
            argv.extend(["--exclude", path])
        argv.extend(["--run", "--maxWorkers=2"])
        specs.append(
            CommandSpec(
                label=f"affected Vitest tests · {manifest.path.relative_to(repo)}",
                display=shlex.join(argv),
                argv=argv,
                cwd=package_dir,
            )
        )
    if smoke_affected:
        specs.append(
            CommandSpec(
                label="007G multi-instance smoke",
                display=f"NOT_RUN: {SEVEN_G_SMOKE.as_posix()} — {SEVEN_G_NOT_RUN_REASON}",
                cwd=repo,
                not_run=SEVEN_G_NOT_RUN_REASON,
            )
        )
    if unowned:
        specs.append(
            missing_spec(
                "affected tests",
                "no discovered package owns changed source files: " + ", ".join(unowned),
            )
        )
    return specs


def first_failing_lines(output: str, exit_code: int | None, limit: int = 4) -> list[str]:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    if exit_code in {0, None}:
        return []
    matching = [line for line in lines if FAILURE_RE.search(line)]
    selected = (matching or lines)[:limit]
    return selected or [f"command exited {exit_code} without output"]


EXCERPT_HEAD = 25
EXCERPT_TAIL = 15
SUMMARY_MAX_LINES = 200


def bounded_excerpt(output: str, head: int = EXCERPT_HEAD, tail: int = EXCERPT_TAIL) -> list[str]:
    """First `head` and last `tail` lines of a failed command's output (token-saving view)."""
    lines = output.rstrip().splitlines()
    if len(lines) <= head + tail:
        return lines
    return lines[:head] + [f"... ({len(lines) - head - tail} lines omitted; see full log) ..."] + lines[-tail:]


def write_command_log(log_dir: Path | None, index: int, spec: "CommandSpec", output: str) -> Path | None:
    if log_dir is None:
        return None
    slug = re.sub(r"[^A-Za-z0-9]+", "-", spec.label).strip("-")[:60] or "command"
    path = log_dir / f"{index:03d}-{slug}.log"
    path.write_text(f"COMMAND: {spec.display}\n\n{output}", encoding="utf-8")
    return path


def is_database_environment_name(name: str) -> bool:
    upper = name.upper()
    if upper == "PG_BIN_DIR" or upper.endswith("_EVIDENCE_PATH"):
        return False
    return (
        upper == 'DIRECT_URL' or "DATABASE" in upper
        or "POSTGRES" in upper
        or bool(re.search(r"(?:^|_)DB(?:_|$)", upper))
        or upper.startswith("PG")
        or bool(re.search(r"(?:^|_)PG(?:16)?(?:_|$)", upper))
        or upper.endswith(("_REQUIRE_REAL_PG", "_REQUIRE_PG", "_REAL_PG_REQUIRED", "_REQUIRE_PG16", "_POSTGRES_REQUIRED"))
    )


def unsafe_database_override(name, value):
    return is_database_environment_name(name) and value not in ('', 'postgresql://user:pass@127.0.0.1:1/baloot?schema=public')


def run_spec(spec: CommandSpec, repo: Path, log_dir: Path | None = None, index: int = 0) -> CommandResult:
    print(f"\nCOMMAND [{spec.label}]: {spec.display}", flush=True)
    start = time.monotonic()
    if any(unsafe_database_override(k, v) for k, v in spec.env.items()):
        return CommandResult(spec, 127, 0.0, 'FAIL_CLOSED: database environment requires the disposable-database lane')
    if spec.unavailable:
        output = f"FAIL_CLOSED: {spec.unavailable}"
        print(output, flush=True)
        result = CommandResult(spec, 127, 0.0, output)
        print(f"EXIT CODE: 127 | DURATION: 0.00s | COMMAND: {spec.display}", flush=True)
        return result
    if spec.not_run:
        output = f"NOT_RUN: {spec.not_run}"
        print(f"{output} | EXIT CODE: NOT_RUN | DURATION: 0.00s | COMMAND: {spec.display}", flush=True)
        return CommandResult(spec, None, 0.0, output)
    if spec.not_applicable:
        return CommandResult(spec, 0, 0.0, f"NOT_APPLICABLE: {spec.not_applicable}")
    env = os.environ.copy()
    for name in tuple(env):
        if is_database_environment_name(name):
            env.pop(name, None)
    env.update(spec.env)
    log_path = write_command_log(log_dir, index, spec, '')
    status_path = log_path.with_suffix('.status.json') if log_path else None
    with contextlib.ExitStack() as stack:
        stream = stack.enter_context(log_path.open('ab+') if log_path
                                     else tempfile.TemporaryFile(mode='w+b'))
        stream.seek(0,os.SEEK_END)
        output_offset=stream.tell()
        if status_path:
            status_path.write_text(json.dumps(dict(state='RUNNING', command=spec.display,
                                                   started=time.time())), encoding='utf-8')
        argv = (["/bin/bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", spec.shell_command]
                if spec.shell_command is not None else spec.argv or [])
        try:
            from resource_lifetime import inherited_fds
            completed = subprocess.run(argv, cwd=spec.cwd or repo, env=env,pass_fds=inherited_fds(),
                                       stdout=stream, stderr=subprocess.STDOUT, check=False)
        except OSError as exc:
            stream.write(f"\nFAIL_CLOSED: command could not be started: {exc}\n".encode())
            completed = subprocess.CompletedProcess(argv, 127)
        stream.flush()
        if status_path:
            status_path.write_text(json.dumps(dict(state='EXIT', command=spec.display,
                                                   exit_code=completed.returncode, duration=time.monotonic()-start)), encoding='utf-8')
        stream.seek(output_offset)
        full_output = stream.read().decode(errors="replace")
        # Keep bounded presentation text; the complete bytes remain in the log.
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        stream.seek(0)
        output = stream.read(65536).decode(errors='replace')
        if size > 131072:
            stream.seek(size - 65536)
            output += "\n... output excerpt; see full log ...\n" + stream.read(65536).decode(errors='replace')
        else:
            output += stream.read(65536).decode(errors='replace')
    duration = time.monotonic() - start

    if completed.returncode:
        if log_path is None or os.environ.get("GATE_FULL_OUTPUT") == "1":
            print(output.rstrip() or f"(no output; exit {completed.returncode})", flush=True)
        else:
            print("\n".join(bounded_excerpt(output)) or f"(no output; exit {completed.returncode})", flush=True)
            print(f"FULL LOG: {log_path}", flush=True)
    print(f"EXIT CODE: {completed.returncode} | DURATION: {duration:.2f}s | COMMAND: {spec.display}", flush=True)
    return CommandResult(spec, completed.returncode, duration, output, full_output=full_output)


def render_summary(head_sha: str, results: list["CommandResult"], log_dir: Path | None, report_path: Path) -> str:
    """Bounded agent-facing summary: one line per command, excerpts for failures only."""
    failed = [r for r in results if r.exit_code not in {0, None}]
    lines = [f"# gate summary {head_sha[:12]}", "",
             f"GATE EXIT CODE: {1 if failed else 0} | commands {len(results)} | failed {len(failed)} | NOT_RUN {sum(r.exit_code is None for r in results)}",
             f"Full report: {report_path}" + (f" | full logs: {log_dir}" if log_dir else ""), ""]
    for i, r in enumerate(results, 1):
        code = "NOT_RUN" if r.exit_code is None else str(r.exit_code)
        lines.append(f"{i:03d} | {'NOT_APPLICABLE | ' if r.spec.not_applicable else ''}{code} | {r.duration:.1f}s | {r.spec.label}")
    for i, r in enumerate(results, 1):
        if r.exit_code in {0, None}:
            continue
        lines += ["", f"## FAILED {i:03d} {r.spec.label} (exit {r.exit_code})", f"command: {r.spec.display}"]
        lines += bounded_excerpt(r.output or f"(no output; exit {r.exit_code})")
    if len(lines) > SUMMARY_MAX_LINES:
        lines = lines[:SUMMARY_MAX_LINES - 1] + [f"... summary truncated at {SUMMARY_MAX_LINES} lines; open the full logs ..."]
    return "\n".join(lines) + "\n"


def markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def render_report(
    repo: Path,
    base: str,
    head_sha: str,
    full: bool,
    manifests: list[PackageManifest],
    verifiers: list[Path],
    workflow_path: Path,
    workflow: list[WorkflowStep],
    results: list[CommandResult],
    changed: list[str],
    selection_error: str | None,
) -> str:
    mode = "full suites" if full else "affected tests"
    lines = [
        "# Local verification gate",
        "",
        f"- Worktree: `{repo}`",
        f"- HEAD: `{head_sha}`",
        f"- Base: `{base}`",
        f"- Test mode: {mode}",
        "- Inherited database, PostgreSQL, and database-lane environment variables are removed for child commands; Prisma generation/typecheck use a placeholder URL.",
        "- This gate does not replace the `heavy.sh` full API run, `localci` lanes, exact-head CI, or review.",
        "",
        "## Discovery",
        "",
        f"Package manifests inspected: {len(manifests)} (root, `apps/api`, and direct `packages/*`).",
    ]
    for manifest in manifests:
        lines.append(f"- `{manifest.path.relative_to(repo)}` scripts:")
        if manifest.scripts:
            for name, command in manifest.scripts.items():
                lines.append(f"  - `{name}` → `{command.replace('`', '\\`')}`")
        else:
            lines.append("  - (none)")
    lines.extend(["", f"Discovered `scripts/verify-*.mjs`: {len(verifiers)}."])
    lines.extend(f"- `{path.relative_to(repo)}`" for path in verifiers)
    lines.extend(["", f"Governance workflow: `{workflow_path.relative_to(repo) if workflow_path.is_relative_to(repo) else workflow_path}`."])
    if workflow:
        lines.append("Selected run steps from `governance-validators` and `game-protocol-contract-index`:")
        lines.extend(f"- `{step.job}` / {step.name}: `{step.command.replace('`', '\\`')}`" for step in workflow)
    else:
        lines.append("- No selected workflow steps were discovered; the gate records this as unavailable.")
    lines.extend(["", "Changed paths considered for affected-test selection:"])
    if changed:
        lines.extend(f"- `{name}`" for name in changed)
    else:
        lines.append("- (none)")
    if selection_error:
        lines.extend(["", f"Affected-test path discovery error: `{selection_error.replace('`', '\\`')}`"])
    lines.extend(
        [
            "",
            "## Results",
            "",
            "| Command | Exit code | Duration | First failing lines |",
            "|---|---:|---:|---|",
        ]
    )
    for result in results:
        failures = first_failing_lines(result.output, result.exit_code)
        failure_text = "<br>".join(f"`{line.replace('`', '\\`')}`" for line in failures) if failures else "—"
        exit_text = "NOT_RUN" if result.exit_code is None else str(result.exit_code)
        lines.append(f"| `{markdown_cell(result.spec.display)}` | {exit_text} | {result.duration:.2f}s | {failure_text} |")
    failed = [result for result in results if result.exit_code not in {0, None}]
    not_run = [result for result in results if result.exit_code is None]
    lines.extend(["", f"Required commands: {len(results)}; failed: {len(failed)}; NOT_RUN: {len(not_run)}."])
    if failed:
        lines.append("Gate result: **FAIL**. Resolve every failed or unavailable required command.")
    else:
        lines.append("Gate result: **PASS** for commands listed above; this report is not a substitute for the additional gates stated above.")
    return "\n".join(lines) + "\n"


def input_identity(repo: Path) -> tuple[str, str]:
    def git(*args):
        result = subprocess.run(['git', '-c', 'core.fsmonitor=false', '-c', 'core.ignoreStat=false',
                                 '-c', 'core.fileMode=true', *args], cwd=repo, text=True,
                                env=dict(os.environ, GIT_NO_REPLACE_OBJECTS='1'), capture_output=True, check=False)
        if result.returncode:
            raise ValueError('cannot verify git input: ' + result.stderr.strip())
        return result.stdout.strip()
    head = git('rev-parse', 'HEAD')
    tree = git('rev-parse', 'HEAD^{tree}')
    if any(entry[:2] != 'H ' for entry in git('ls-files', '-v', '-z').split('\0') if entry):
        raise ValueError('index flags hide tracked execution inputs')
    if git('status', '--porcelain', '--untracked-files=all'):
        raise ValueError('worktree/index or untracked execution inputs changed during gate')
    files = []
    for entry in git('ls-tree', '-r', '-z', '--full-tree', head).split('\0'):
        if not entry:
            continue
        info, name = entry.split('\t', 1)
        mode, kind, oid = info.split()
        path = repo / name
        if any(parent.is_symlink() for parent in path.parents if parent != repo and repo in parent.parents):
            raise ValueError('symlinked tracked input directory: ' + name)
        if mode == '120000' and path.is_symlink():
            result = subprocess.run(['git', 'hash-object', '--no-filters', '--stdin'], cwd=repo,
                                    input=os.fsencode(os.readlink(path)), capture_output=True, check=True)
            if result.stdout.decode().strip() == oid:
                continue
        elif mode in {'100644', '100755'} and path.is_file() and not path.is_symlink():
            if bool(path.stat().st_mode & 0o100) == (mode == '100755'):
                files.append((name, oid))
                continue
        raise ValueError('tracked input type/mode/bytes differ from HEAD: ' + name)
    for offset in range(0, len(files), 256):
        batch = files[offset:offset+256]
        if git('hash-object', '--no-filters', '--', *[name for name, _ in batch]).splitlines() != [oid for _, oid in batch]:
            raise ValueError('tracked input bytes differ from captured tree')
    excludes = ['node_modules','build','dist','coverage','out','.next','.dart_tool','.pub-cache','.pub','.gradle','graphify-out','.graphify-tools']
    metadata = ['.autopilot/*.'+s for s in ('md','txt','log','patch')]+['.autopilot/round-verdict.json','.status-ledger/*.json','.autopilot/npm-cache/**']
    from gate_flutter_outputs import validate as flutter_outputs
    declared_flutter = flutter_outputs(repo)
    ignored = git('ls-files','--others','--ignored','--exclude-standard','-z','--','.',
           *[':(exclude,glob)**/'+d+'/**' for d in excludes], *[':(exclude,glob)'+p for p in metadata])
    if set(filter(None,ignored.split('\0'))) - declared_flutter:
        raise ValueError('ignored executable/configuration input outside declared build outputs')
    if git('write-tree') != tree:
        raise ValueError('index tree differs from captured commit')
    return head, tree


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "commit-trailers":
        return trailer_cli(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--full", action="store_true", help="run all discovered package test suites")
    parser.add_argument("--baseline", action="store_true", help="observe repository lanes on clean main; exclude PR-only commit audit")
    args = parser.parse_args(argv)

    try:
        repo = repository_root(args.worktree.resolve())
        initial_identity = input_identity(repo)
        manifests = package_manifests(repo)
    except (OSError, ValueError, Exception) as exc:
        print(f"FAIL_CLOSED: repository discovery failed: {exc}", file=sys.stderr)
        return 2
    if not manifests:
        print("FAIL_CLOSED: no root/apps/api/packages package.json manifests found", file=sys.stderr)
        return 2
    for manifest in manifests:
        package_dir = manifest.path.parent if manifest.path.name == "package.json" else manifest.path
        modules = (package_dir if package_dir.is_absolute() else repo / package_dir) / "node_modules"
        if modules.is_symlink():
            print(f"FAIL_CLOSED: {modules} is a symlink to {os.readlink(modules)}; install this worktree with devtools/wt.py instead of sharing node_modules", file=sys.stderr)
            return 2

    head_sha = initial_identity[0]
    base_ref = args.base
    base_result = subprocess.run(["git", "rev-parse", "--verify", base_ref+'^{commit}'], cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    base_sha = base_result.stdout.strip() if base_result.returncode == 0 else ""
    if not re.fullmatch(r'[0-9a-f]{40}', base_sha):
        print('FAIL_CLOSED: cannot capture base commit', file=sys.stderr);return 2
    if args.baseline and (base_ref != 'origin/main' or head_sha != base_sha or not os.environ.get('BALOOT_GATE_BASELINE_OUT')):
        print('FAIL_CLOSED: baseline requires clean captured main and an output path', file=sys.stderr)
        return 2
    args.base = base_sha
    def stable_inputs():
        current = subprocess.run(['git','rev-parse','--verify',base_ref+'^{commit}'],cwd=repo,text=True,capture_output=True)
        if current.returncode or current.stdout.strip()!=base_sha:raise ValueError('base moved during gate')
        return input_identity(repo)
    changed, selection_error = git_changed_files(repo, base_sha)
    if selection_error:
        print(f"FAIL_CLOSED: affected-test file discovery failed: {selection_error}", flush=True)

    workflow_path, workflow = governance_steps(repo)
    heavy_script = Path(__file__).resolve().parents[1] / "heavy.sh"
    verifiers = verifier_files(repo)
    print("DISCOVERY: package manifests and scripts")
    for manifest in manifests:
        print(f"  {manifest.path.relative_to(repo)}")
        for name, command in manifest.scripts.items():
            print(f"    {name}: {command}")
    print(f"DISCOVERY: found {len(verifiers)} scripts/verify-*.mjs")
    for path in verifiers:
        print(f"  {path.relative_to(repo)}")
    print(f"DISCOVERY: selected {len(workflow)} verification run steps from {workflow_path}")
    for step in workflow:
        print(f"  {step.job} / {step.name}: {step.command}")

    specs: list[CommandSpec] = []
    api_manifests = [manifest for manifest in manifests if manifest.path.parent == repo / "apps" / "api"]
    db_generate = [(manifest, name) for manifest, name in scripts_named(manifests, lambda name: name == "db:generate")]
    if not db_generate:
        append_unique(specs, missing_spec("Prisma client generation", "no db:generate package script was found before typecheck:specs"))
    else:
        for manifest, name in db_generate:
            spec = script_spec(repo, manifest, name, "Prisma client generation prerequisite")
            spec.env["DATABASE_URL"] = "postgresql://user:pass@127.0.0.1:1/baloot?schema=public"
            append_unique(specs, spec)
    if not api_manifests:
        append_unique(specs, missing_spec("API verification scripts", "apps/api/package.json was not discovered"))

    for wanted in ('build:rule-engine', 'build:game-protocol'):
        found = [(manifest, name) for manifest, name in scripts_named(manifests, lambda name, w=wanted: name == w)
                 if manifest.path.parent == repo]
        if not found:
            append_unique(specs, missing_spec(wanted + ' prerequisite', 'root package.json has no ' + wanted))
        for manifest, name in found:
            append_unique(specs, script_spec(repo, manifest, name, wanted + ' prerequisite'))

    package_specs, _ = discover_package_checks(repo, manifests)
    for spec in package_specs:
        append_unique(specs, spec)

    workflow_found = bool(workflow_path.is_file() and workflow)
    if not workflow_found:
        append_unique(specs, missing_spec("governance validators", "baloot-governance-ci.yml or its verification run steps are unavailable"))
    else:
        for spec in workflow_specs(repo, workflow_path, workflow, base_sha, head_sha, heavy_script):
            append_unique(specs, spec)

    verifier_names = {path.name for path in verifiers}
    if "verify-sec04-private-delivery-boundary.mjs" not in verifier_names:
        append_unique(specs, missing_spec("SEC-04", "scripts/verify-sec04-private-delivery-boundary.mjs was not discovered"))
    elif not any("verify-sec04-private-delivery-boundary.mjs" in step.command for step in workflow):
        append_unique(specs, missing_spec("SEC-04", "the governance workflow does not invoke the discovered SEC-04 validator"))
    if "verify-sensitive-log-redaction.mjs" not in verifier_names:
        append_unique(specs, missing_spec("sensitive-log redaction", "scripts/verify-sensitive-log-redaction.mjs was not discovered"))
    elif not any("verify-sensitive-log-redaction.mjs" in step.command for step in workflow):
        append_unique(specs, missing_spec("sensitive-log redaction", "the governance workflow does not invoke the discovered validator"))

    for argv_item in gate_commands(repo, args.base):
        if args.baseline and len(argv_item) > 2 and argv_item[2] == 'commit-trailers':
            continue
        label = "git diff --check" if argv_item[0] == "git" else "commit trailers"
        pinned = argv_item[:3] == ['git','diff','--check'] and len(argv_item)==4
        if pinned:argv_item[-1] = f'{base_sha}...{head_sha}'
        append_unique(specs, CommandSpec(label=label, display=shlex.join(argv_item), argv=argv_item, cwd=repo, cache_safe=pinned))

    if args.full:
        if not heavy_script.is_file():
            append_unique(specs, missing_spec("heavy.sh", f"required heavy-run wrapper is unavailable: {heavy_script}"))
        api_build = [(manifest, name) for manifest, name in scripts_named(manifests, lambda name: name == "build:api")]
        if not api_build:
            append_unique(specs, missing_spec("API test build prerequisite", "no build:api package script was found before full suites"))
        for manifest, name in api_build:
            spec = script_spec(repo, manifest, name, "API and workspace build prerequisite for full suites")
            spec.env["DATABASE_URL"] = "postgresql://user:pass@127.0.0.1:1/baloot?schema=public"
            append_unique(specs, spec)
        for spec in add_test_specs(repo, manifests, changed, True, heavy_script):
            append_unique(specs, spec)
    else:
        if selection_error:
            append_unique(specs, missing_spec("affected tests", selection_error))
        elif args.baseline and not changed:
            specs.append(CommandSpec(label="affected tests", display="NOT_APPLICABLE: clean main baseline has no affected PR paths", not_applicable="clean main baseline; repository-wide lanes remain mandatory"))
        elif docs_only_changed_paths(changed):
            specs.append(CommandSpec(label="affected tests", display="NOT_APPLICABLE: docs-only; no test inputs by construction", not_applicable="docs-only change; every changed path is documentation"))
        else:
            covered_tests = set()  # Selection precedes execution; no workflow text can supply coverage.
            if any(str(path).startswith("apps/api/") for path in changed):
                for wanted in ("build:rule-engine", "build:game-protocol"):
                    found = [(manifest, name) for manifest, name in scripts_named(manifests, lambda name, w=wanted: name == w)
                             if manifest.path.parent == repo]
                    if not found:
                        append_unique(specs, missing_spec(f"{wanted} prerequisite", f"root package.json has no {wanted} script before API tests"))
                    for manifest, name in found:
                        append_unique(specs, script_spec(repo, manifest, name, f"{wanted} prerequisite for affected API tests"))
                for manifest, name in db_generate:
                    if manifest.path.parent == repo / "apps" / "api" or manifest.path.parent == repo:
                        spec = script_spec(repo, manifest, name, "Prisma client regeneration prerequisite before affected API tests")
                        spec.env["DATABASE_URL"] = "postgresql://user:pass@127.0.0.1:1/baloot?schema=public"
                        spec.env["GATE_PRISMA_REGEN"] = "after-reinstall"
                        append_unique(specs, spec)
            for pkg in sorted({str(p).split("/")[1] for p in changed if str(p).startswith("packages/") and str(p).count("/") >= 2}):
                for manifest, name in scripts_named(manifests, lambda name, w=f"test:{pkg}": name == w):
                    if manifest.path.parent == repo:
                        append_unique(specs, script_spec(repo, manifest, name, f"package tests for changed packages/{pkg}"))
            for spec in add_test_specs(repo, manifests, changed, False, heavy_script, covered_tests):
                append_unique(specs, spec)

    try:
        log_dir = Path(tempfile.mkdtemp(prefix=f"gate-{head_sha[:12]}-", suffix="-logs", dir=repo.parent))
    except OSError as exc:
        print(f"FAIL_CLOSED: could not create gate log dir: {exc}", file=sys.stderr)
        return 1
    for spec in specs:spec.repository = repo
    import gate_speed
    _skipped = gate_speed.area_skip(specs, changed, selection_error)
    if _skipped:
        print(f"SPEED: area skip marked {_skipped} server-side lane(s) NOT_APPLICABLE (mobile/docs-only change)", flush=True)
    _tree = gate_speed.tree_sha(repo)
    _baseline = {} if os.environ.get("BALOOT_GATE_BASELINE_OUT") else gate_speed.load_baseline(repo)
    planned_inventory=[spec.display for spec in specs]
    results = []; executed_tests = set()
    for i, spec in enumerate(specs, 1):
        try:
            if stable_inputs() != initial_identity:
                raise ValueError('HEAD/tree changed during gate')
        except ValueError as exc:
            print(f"FAIL_CLOSED: {exc}; no result cache or baseline published", flush=True)
            return 1
        if gate_speed.cached_pass(_tree, spec):
            print(f"SPEED: cached PASS on identical tree {_tree[:12]}: {spec.label}", flush=True)
            results.append(CommandResult(spec, 0, 0.0, f"CACHED PASS (identical tree {_tree[:12]}, lesson 75)"))
            continue
        if spec.label == 'affected node:test tests' and spec.argv and spec.argv[:2] == ['node','--test']:
            remaining=[name for name in spec.argv[2:] if (repo/name).resolve() not in executed_tests]
            if not remaining:
                results.append(CommandResult(spec,0,0.0,'REUSED: every test file already passed in this run'));continue
            spec.argv=['node','--test',*remaining];spec.display=shlex.join(spec.argv)
        r = run_spec(spec, repo, log_dir, i)
        if r.exit_code==0 and not (spec.not_applicable or spec.not_run or spec.unavailable):
            executed_tests.update(spec.node_test_files)
        from gate_failures import tap_failures
        try:r.failures=tap_failures(r.full_output or r.output) if r.exit_code==1 else None
        except (ValueError,yaml.YAMLError):r.failures=None
        _pre = gate_speed.preexisting_on_main(_baseline, spec, r.exit_code, base_sha, r.failures)
        if _pre:
            print(f"SPEED: {_pre}: {spec.label}", flush=True)
            r = CommandResult(spec, 0, r.duration, f"{_pre}\n{r.output if hasattr(r, 'output') else ''}")
        results.append(r)
    try:
        if stable_inputs() != initial_identity:
            raise ValueError('HEAD/tree changed during gate')
    except ValueError as exc:
        print(f"FAIL_CLOSED: {exc}; no result cache or baseline published", flush=True)
        return 1
    for result in results:
        if not result.output.startswith('PRE-EXISTING'):
            gate_speed.record_pass(_tree, result.spec, result.exit_code)
    setup_valid = all(r.exit_code == 0 and not r.output.startswith('PRE-EXISTING')
                      for r in results if 'prerequisite' in r.spec.label.lower())
    baseline_complete = not any(r.spec.unavailable or r.spec.not_run or
        (not r.spec.not_applicable and (type(r.exit_code) is not int or
         r.exit_code in (124, 125, 126, 127, 137, 143) or r.exit_code < 0)) for r in results)
    if setup_valid and baseline_complete:
        gate_speed.write_baseline_out(results, head_sha, repo)
        if os.environ.get('BALOOT_GATE_BASELINE_OUT'):
            path = Path(os.environ['BALOOT_GATE_BASELINE_OUT'])
            baseline_out = json.loads(path.read_text())
            baseline_out.update(setup_valid=True, input_tree=initial_identity[1], complete=True)
            path.write_text(json.dumps(baseline_out, indent=1))
    import hashlib
    census_rows=[]
    for index,result in enumerate(results):
        output=(result.full_output if result.full_output is not None else result.output).encode()
        path=log_dir/f'census-{index:04d}.log';path.write_bytes(output)
        census_rows.append(dict(command=result.spec.display,exit_code=result.exit_code,output_path=str(path),output_sha256=hashlib.sha256(output).hexdigest()))
    census_path=repo.parent/f'gate-{head_sha[:12]}.commands.jsonl'
    census_path.write_text(''.join(json.dumps(row)+'\n' for row in census_rows))
    from gate_run_manifest import execution
    census_meta=execution(head_sha,base_sha,initial_identity[1],results,planned_inventory)
    census_meta['complete']=census_meta['complete'] and all(type(r.exit_code) is int for r in results)
    census_meta['census_sha256']=hashlib.sha256(census_path.read_bytes()).hexdigest()
    meta_path=Path(str(census_path)+'.seal.json');meta_path.write_text(json.dumps(census_meta,sort_keys=True)+'\n')
    print('COMMAND_CENSUS: '+str(census_path)+' '+hashlib.sha256(meta_path.read_bytes()).hexdigest(),flush=True)
    gate_speed.record_stats(head_sha, results, _skipped)
    report = render_report(
        repo,
        args.base,
        head_sha,
        args.full,
        manifests,
        verifiers,
        workflow_path,
        workflow,
        results,
        changed,
        selection_error,
    )
    report_path = repo.parent / f"gate-{head_sha[:12]}.md"
    summary_path = repo.parent / f"gate-{head_sha[:12]}-summary.md"
    summary = render_summary(head_sha, results, log_dir, report_path)
    if os.environ.get("GATE_FULL_OUTPUT") == "1":
        print("\n" + report, flush=True)
    try:
        report_path.write_text(report, encoding="utf-8")
        summary_path.write_text(summary, encoding="utf-8")
    except OSError as exc:
        print(f"FAIL_CLOSED: could not write gate report {report_path}: {exc}", file=sys.stderr)
        return 1
    print("\n" + summary, flush=True)
    print(f"\nREPORT: {report_path}")
    print(f"SUMMARY: {summary_path}  (read this first; open full logs only for a specific failure)")
    if os.environ.get('BALOOT_GATE_MANIFEST'):
        from gate_run_manifest import execution
        Path(os.environ['BALOOT_GATE_MANIFEST']).write_text(json.dumps(execution(head_sha,base_sha,initial_identity[1],results,planned_inventory),sort_keys=True)+'\n')
    print(f"GATE EXIT CODE: {1 if any(result.exit_code not in {0, None} for result in results) else 0}")
    return 1 if any(result.exit_code not in {0, None} for result in results) else 0


if __name__ == "__main__":
    import gate_slots
    # commit-trailers only parses commit messages: it must not queue behind heavy gates (2026-11-05, #1645 stalled).
    _gate_slot = None if sys.argv[1:2] == ["commit-trailers"] else gate_slots.acquire()
    raise SystemExit(main())
