#!/usr/bin/env python3
"""Discover and run the repository's local verification gate."""

from __future__ import annotations

import argparse
import os
import re
import shlex
import subprocess
import threading
import builtins
from concurrent.futures import ThreadPoolExecutor
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from common import PackageManifest, WorkflowStep, governance_steps, package_manifests, repository_root, verifier_files
from gate_workflow_inputs import workflow_test_inputs
from gate_dart_inputs import dart_test_specs
from mainsync import gate_commands, trailer_cli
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


@dataclass
class CommandResult:
    spec: CommandSpec
    exit_code: int | None
    duration: float
    output: str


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

    for step in steps:
        if step.command.startswith("__UNAVAILABLE__:"):
            specs.append(missing_spec("governance workflow step", step.command.partition(":")[2].strip()))
            continue
        env: dict[str, str] = {}
        if "$GITHUB_OUTPUT" in step.command:
            env["GITHUB_OUTPUT"] = os.devnull
        if "LEGAL_CONSENT_BASE_SHA" in step.command or "LEGAL_CONSENT_HEAD_SHA" in step.command:
            env["LEGAL_CONSENT_BASE_SHA"] = base_sha
            env["LEGAL_CONSENT_HEAD_SHA"] = head_sha
        is_mutation_suite = "mutation test" in step.name.lower() and "--test" in step.command
        argv = [str(heavy_script), "bash", "-lc", step.command] if is_mutation_suite else None
        display = shlex.join(argv) if argv else step.command
        specs.append(
            CommandSpec(
                label=f"governance workflow · {step.job} · {step.name}",
                display=display,
                argv=argv,
                shell_command=None if argv else step.command,
                cwd=repo,
                env=env,
            )
        )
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
        "DATABASE" in upper
        or "POSTGRES" in upper
        or bool(re.search(r"(?:^|_)DB(?:_|$)", upper))
        or upper.startswith("PG")
        or bool(re.search(r"(?:^|_)PG(?:16)?(?:_|$)", upper))
        or upper.endswith(("_REQUIRE_REAL_PG", "_REQUIRE_PG", "_REAL_PG_REQUIRED", "_REQUIRE_PG16", "_POSTGRES_REQUIRED"))
    )


_PRINT_LOCK = threading.Lock()


def run_spec(spec: CommandSpec, repo: Path, log_dir: Path | None = None, index: int = 0) -> CommandResult:
    """Run one command; its console block is printed in one piece (lesson 56: steps may run concurrently)."""
    buf: list[str] = []

    def print(*parts, flush: bool = False, **_kw):  # noqa: A001 - local shadow collects this command's block
        buf.append(" ".join(str(p) for p in parts))

    try:
        return _run_spec_inner(spec, repo, log_dir, index, print)
    finally:
        with _PRINT_LOCK:
            builtins.print("\n".join(buf), flush=True)


def _run_spec_inner(spec: CommandSpec, repo: Path, log_dir: Path | None, index: int, print) -> CommandResult:  # noqa: A002
    print(f"\nCOMMAND [{spec.label}]: {spec.display}", flush=True)
    start = time.monotonic()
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
    try:
        if spec.shell_command is not None:
            completed = subprocess.run(
                spec.shell_command,
                cwd=spec.cwd or repo,
                env=env,
                shell=True,
                executable="/bin/bash",
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
        else:
            completed = subprocess.run(
                spec.argv or [],
                cwd=spec.cwd or repo,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                check=False,
            )
    except OSError as exc:
        duration = time.monotonic() - start
        output = f"FAIL_CLOSED: command could not be started: {exc}"
        print(output, flush=True)
        print(f"EXIT CODE: 127 | DURATION: {duration:.2f}s | COMMAND: {spec.display}", flush=True)
        return CommandResult(spec, 127, duration, output)
    duration = time.monotonic() - start
    output = completed.stdout or ""
    log_path = write_command_log(log_dir, index, spec, output)
    if completed.returncode:
        if log_path is None or os.environ.get("GATE_FULL_OUTPUT") == "1":
            print(output.rstrip() or f"(no output; exit {completed.returncode})", flush=True)
        else:
            print("\n".join(bounded_excerpt(output)) or f"(no output; exit {completed.returncode})", flush=True)
            print(f"FULL LOG: {log_path}", flush=True)
    print(f"EXIT CODE: {completed.returncode} | DURATION: {duration:.2f}s | COMMAND: {spec.display}", flush=True)
    return CommandResult(spec, completed.returncode, duration, output)



_BARRIER_RE = re.compile(r"(^|[\s/])(npm (ci|install)|npm --prefix \S+ (ci|install)|db:generate|prisma generate|generate:|build:|build-|tsc -b|--build\b)")


def _is_barrier(spec: CommandSpec) -> bool:
    """Setup steps later steps depend on (install, generate, build) run alone, after everything before them."""
    text = f"{spec.label} {spec.display}"
    return bool(_BARRIER_RE.search(text)) or "prerequisite" in spec.label.lower()


def run_specs(specs: list[CommandSpec], repo: Path, log_dir: Path | None) -> list[CommandResult]:
    """Lesson 56: run independent steps concurrently between barriers. GATE_PARALLEL=1 restores the serial gate.

    Order of results always equals the order of specs, so reports and summaries are unchanged."""
    try:
        workers = max(1, int(os.environ.get("GATE_PARALLEL", "3")))
    except ValueError:
        workers = 1
    indexed = list(enumerate(specs, 1))
    if workers == 1:
        return [run_spec(spec, repo, log_dir, i) for i, spec in indexed]
    results: dict[int, CommandResult] = {}
    batch: list[tuple[int, CommandSpec]] = []

    def flush_batch() -> None:
        if not batch:
            return
        with ThreadPoolExecutor(max_workers=min(workers, len(batch))) as pool:
            futures = {i: pool.submit(run_spec, spec, repo, log_dir, i) for i, spec in batch}
            for i, fut in futures.items():
                results[i] = fut.result()
        batch.clear()

    for i, spec in indexed:
        if _is_barrier(spec):
            flush_batch()
            results[i] = run_spec(spec, repo, log_dir, i)
        else:
            batch.append((i, spec))
    flush_batch()
    return [results[i] for i, _ in indexed]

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


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "commit-trailers":
        return trailer_cli(argv[1:])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--full", action="store_true", help="run all discovered package test suites")
    args = parser.parse_args(argv)

    try:
        repo = repository_root(args.worktree.resolve())
        manifests = package_manifests(repo)
    except (OSError, ValueError, Exception) as exc:
        print(f"FAIL_CLOSED: repository discovery failed: {exc}", file=sys.stderr)
        return 2
    if not manifests:
        print("FAIL_CLOSED: no root/apps/api/packages package.json manifests found", file=sys.stderr)
        return 2
    # Supervisor 2026-11-06 (#1558 r5): node_modules symlinked to another worktree gave a stale/partial install and a
    # certain-red gate (TS7016 express). Each worktree owns its install (devtools/wt.py); refuse shared installs up front.
    for manifest in manifests:
        package_dir = manifest.path.parent if manifest.path.name == "package.json" else manifest.path
        modules = (package_dir if package_dir.is_absolute() else repo / package_dir) / "node_modules"
        if modules.is_symlink():
            print(f"FAIL_CLOSED: {modules} is a symlink to {os.readlink(modules)}; install this worktree with devtools/wt.py instead of sharing node_modules", file=sys.stderr)
            return 2

    head_result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if head_result.returncode:
        print(f"FAIL_CLOSED: cannot resolve HEAD: {head_result.stderr.strip()}", file=sys.stderr)
        return 2
    head_sha = head_result.stdout.strip()
    base_result = subprocess.run(["git", "rev-parse", "--verify", args.base], cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    base_sha = base_result.stdout.strip() if base_result.returncode == 0 else ""
    changed, selection_error = git_changed_files(repo, args.base)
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
        label = "git diff --check" if argv_item[0] == "git" else "commit trailers"
        append_unique(specs, CommandSpec(label=label, display=shlex.join(argv_item), argv=argv_item, cwd=repo))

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
        elif docs_only_changed_paths(changed):
            specs.append(CommandSpec(label="affected tests", display="NOT_APPLICABLE: docs-only; no test inputs by construction", not_applicable="docs-only change; every changed path is documentation"))
        else:
            covered_tests = workflow_test_coverage(repo, manifests, workflow)
            # Supervisor 2026-11-08 (root fix, #1681: 10 affected API spec files failed with 'Failed to resolve entry for package
            # "@baloot/rule-engine"'): API tests import built workspace packages. When apps/api changes, run the same workspace
            # builds the API's own prebuild runs (build:rule-engine, build:game-protocol) before the affected tests.
            if any(str(path).startswith("apps/api/") for path in changed):
                for wanted in ("build:rule-engine", "build:game-protocol"):
                    found = [(manifest, name) for manifest, name in scripts_named(manifests, lambda name, w=wanted: name == w)
                             if manifest.path.parent == repo]
                    if not found:
                        append_unique(specs, missing_spec(f"{wanted} prerequisite", f"root package.json has no {wanted} script before API tests"))
                    for manifest, name in found:
                        append_unique(specs, script_spec(repo, manifest, name, f"{wanted} prerequisite for affected API tests"))
            # Supervisor 2026-11-08 (deep review P0: a packages/rule-engine/src change passed locally while rule-engine-ci failed;
            # its tests import ../dist and only the root script builds + runs them): every changed workspace package runs its root
            # "test:<package>" script (build included), the same command its CI workflow runs.
            for pkg in sorted({str(p).split("/")[1] for p in changed if str(p).startswith("packages/") and str(p).count("/") >= 2}):
                for manifest, name in scripts_named(manifests, lambda name, w=f"test:{pkg}": name == w):
                    if manifest.path.parent == repo:
                        append_unique(specs, script_spec(repo, manifest, name, f"package tests for changed packages/{pkg}"))
            for spec in add_test_specs(repo, manifests, changed, False, heavy_script, covered_tests):
                append_unique(specs, spec)

    log_dir = repo.parent / f"gate-{head_sha[:12]}-logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        print(f"FAIL_CLOSED: could not create gate log dir {log_dir}: {exc}", file=sys.stderr)
        return 1
    results = run_specs(specs, repo, log_dir)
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
    print(f"GATE EXIT CODE: {1 if any(result.exit_code not in {0, None} for result in results) else 0}")
    return 1 if any(result.exit_code not in {0, None} for result in results) else 0


if __name__ == "__main__":
    import gate_slots
    # commit-trailers only parses commit messages: it must not queue behind heavy gates (2026-11-05, #1645 stalled).
    _gate_slot = None if sys.argv[1:2] == ["commit-trailers"] else gate_slots.acquire()
    raise SystemExit(main())
