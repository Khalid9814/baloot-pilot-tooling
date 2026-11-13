"""Test input discovery shared by the gate selectors."""

from __future__ import annotations

import glob
import atexit
import json
import os
import re
import shlex
import subprocess
from pathlib import Path

from common import PackageManifest, WorkflowStep


SOURCE_SUFFIXES = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"}
TEST_FILE_RE = re.compile(r"(?:\.test|\.spec)\.(?:[cm]?js|[cm]?ts)$", re.I)
ANY_TEST_FILE_RE = re.compile(r"(?:\.test|\.spec)\.(?:[cm]?js|jsx?|tsx?)$", re.I)
LOCAL_FILE_REFERENCE_RE = re.compile(r"([A-Za-z0-9_./-]+\.(?:tsx?|jsx?|[cm]?js))")
IMPORT_DEPENDENCY_CACHE: dict[Path, set[Path]] = {}
IMPORT_SCAN_FAILED = Path("__gate_import_scan_failed__")
_IMPORT_AST_PROCESS: subprocess.Popen[str] | None = None
SEVEN_G_SMOKE = Path("apps/api/src/game/runtime-recovery-007g-multi-instance.smoke.spec.ts")
SEVEN_G_NOT_RUN_REASON = (
    "requires an isolated synthetic PostgreSQL database plus DATABASE_URL, JWT_SECRET, "
    "and UNIFONIC_API_KEY; affected-test mode does not provision that environment"
)


def git_changed_files(repo: Path, base: str) -> tuple[list[str], str | None]:
    commands = [
        # supervisor 2026-11-08 (deep review): --no-renames so a renamed/moved module also lists its OLD path (its importers fail in CI)
        ["git", "diff", "--name-only", "--no-renames", f"{base}...HEAD"],
        ["git", "diff", "--name-only", "--no-renames"],
        ["git", "diff", "--cached", "--name-only", "--no-renames"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ]
    names: set[str] = set()
    for argv in commands:
        result = subprocess.run(argv, cwd=repo, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if result.returncode:
            return sorted(names), f"{shlex.join(argv)} exited {result.returncode}: {(result.stderr or result.stdout).strip()}"
        names.update(line.strip() for line in result.stdout.splitlines() if line.strip())
    return sorted(names), None


def is_documentation_path(repository_path: str) -> bool:
    """Mirror scripts/ci/docs-only-pr-classifier.mjs:isDocumentationPath."""
    if not repository_path or repository_path.startswith("/") or "\\" in repository_path:
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in repository_path):
        return False
    parts = repository_path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        return False
    basename = parts[-1]
    if basename in {"AGENTS.md", "CLAUDE.md"}:
        return False
    if repository_path == ".codex" or repository_path.startswith(".codex/"):
        return False
    if repository_path == ".github" or repository_path.startswith(".github/"):
        return False
    if repository_path == "docs/agents" or repository_path.startswith("docs/agents/"):
        return False
    if repository_path == "docs/rules" or repository_path.startswith("docs/rules/"):
        return False
    return basename == "README.md" or basename.endswith(".md")


def docs_only_changed_paths(changed: list[str]) -> bool:
    """True only for a nonempty complete changed-path set of CI-classified docs."""
    return bool(changed) and all(is_documentation_path(path) for path in changed)


def resolve_relative_import(repo: Path, importer: Path, reference: str) -> Path | None:
    if not reference.startswith("."):
        return None
    target = (importer.parent / reference).resolve()
    candidates = [target]
    suffixes = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json")
    if not target.is_file():
        candidates.extend(Path(f"{target}{suffix}") for suffix in suffixes)
        if target.suffix:
            candidates.extend(target.with_suffix(suffix) for suffix in suffixes)
        candidates.extend(target / f"index{suffix}" for suffix in suffixes[:-1])
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            resolved.relative_to(repo)
        except (OSError, ValueError):
            continue
        if resolved.is_file():
            return resolved
    return None


def _typescript_source_refs(repo: Path, filename: Path, content: str) -> tuple[set[str], set[str]]:
    """Read module references and string literals with the repository TypeScript AST."""
    global _IMPORT_AST_PROCESS
    helper = Path(__file__).with_name("gate_import_refs.cjs")
    if _IMPORT_AST_PROCESS is None or _IMPORT_AST_PROCESS.poll() is not None:
        _IMPORT_AST_PROCESS = subprocess.Popen(
            ["node", str(helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1,
        )
        atexit.register(_stop_import_ast_process)
    assert _IMPORT_AST_PROCESS.stdin and _IMPORT_AST_PROCESS.stdout
    request = json.dumps({"repo": str(repo), "filename": str(filename), "content": content})
    _IMPORT_AST_PROCESS.stdin.write(request + "\n")
    _IMPORT_AST_PROCESS.stdin.flush()
    line = _IMPORT_AST_PROCESS.stdout.readline()
    if not line:
        error = _IMPORT_AST_PROCESS.stderr.read().strip() if _IMPORT_AST_PROCESS.stderr else ""
        raise ValueError(error or f"TypeScript import helper stopped for {filename}")
    response = json.loads(line)
    if not isinstance(response, dict) or not response.get("ok"):
        message = response.get("error") if isinstance(response, dict) else None
        raise ValueError(message or f"TypeScript import parse failed for {filename}")
    references = response.get("imports")
    literals = response.get("fileReferences")
    if not isinstance(references, list) or any(not isinstance(item, str) for item in references):
        raise ValueError(f"TypeScript import helper returned invalid data for {filename}")
    if not isinstance(literals, list) or any(not isinstance(item, str) for item in literals):
        raise ValueError(f"TypeScript literal helper returned invalid data for {filename}")
    local_refs = {
        match.group(1) for literal in literals
        if (match := LOCAL_FILE_REFERENCE_RE.search(literal)) is not None
    }
    return set(references), local_refs


def _stop_import_ast_process() -> None:
    global _IMPORT_AST_PROCESS
    if _IMPORT_AST_PROCESS is not None and _IMPORT_AST_PROCESS.poll() is None:
        _IMPORT_AST_PROCESS.terminate()
        _IMPORT_AST_PROCESS.wait(timeout=2)
    _IMPORT_AST_PROCESS = None


def imported_paths(repo: Path, entry: Path) -> set[Path]:
    """Return an entry point and its statically imported local modules."""
    found: set[Path] = set()
    pending = [entry.resolve()]
    while pending:
        current = pending.pop()
        try:
            current.relative_to(repo)
        except ValueError:
            continue
        if current in found or not current.is_file():
            continue
        found.add(current)
        dependencies = IMPORT_DEPENDENCY_CACHE.get(current)
        if dependencies is not None:
            if IMPORT_SCAN_FAILED in dependencies:
                return found | {IMPORT_SCAN_FAILED}
            pending.extend(dependencies - found)
            continue
        try:
            content = current.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            IMPORT_DEPENDENCY_CACHE[current] = set()
            continue
        try:
            references, literal_refs = _typescript_source_refs(repo, current, content)
        except (OSError, ValueError, json.JSONDecodeError, subprocess.SubprocessError):
            IMPORT_DEPENDENCY_CACHE[current] = {IMPORT_SCAN_FAILED}
            return found | {IMPORT_SCAN_FAILED}
        dependencies = set()
        for reference in references:
            dependency = resolve_relative_import(repo, current, reference)
            if dependency is not None:
                dependencies.add(dependency)
        for reference in literal_refs:
            candidates = (
                [resolve_relative_import(repo, current, reference)]
                if reference.startswith(".")
                else [(repo / reference).resolve(), (current.parent / reference).resolve()]
            )
            for dependency in candidates:
                if dependency is None:
                    continue
                try:
                    dependency.relative_to(repo)
                except ValueError:
                    continue
                if dependency.is_file():
                    dependencies.add(dependency)
        IMPORT_DEPENDENCY_CACHE[current] = dependencies
        pending.extend(dependencies - found)
    return found


def is_node_test_file(path: Path) -> bool:
    if path.suffix.lower() not in {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts"}:
        return False
    is_test_name = TEST_FILE_RE.search(path.name) is not None
    if not path.is_file():
        return False
    try:
        content = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return is_test_name
    try:
        imports, _ = _typescript_source_refs(path.parent, path, content)
        return "node:test" in imports
    except (ValueError, subprocess.SubprocessError):
        return is_test_name


def discover_node_test_files(repo: Path, *, include_indirect: bool = False) -> set[Path]:
    """Find node:test files without descending into dependencies or build output."""
    ignored = {".git", "node_modules", ".dart_tool", ".next", "build", "dist", "coverage", "out"}
    found: set[Path] = set()
    for directory, subdirectories, filenames in os.walk(repo):
        subdirectories[:] = [name for name in subdirectories if name not in ignored]
        for filename in filenames:
            if TEST_FILE_RE.search(filename):
                path = Path(directory) / filename
                if include_indirect or is_node_test_file(path):
                    found.add(path.resolve())
    return found


def discover_vitest_test_files(repo: Path) -> set[Path]:
    ignored = {".git", "node_modules", ".dart_tool", ".next", "build", "dist", "coverage", "out"}
    found: set[Path] = set()
    for directory, subdirectories, filenames in os.walk(repo):
        subdirectories[:] = [name for name in subdirectories if name not in ignored]
        for filename in filenames:
            if not ANY_TEST_FILE_RE.search(filename):
                continue
            path = Path(directory) / filename
            try:
                imports, _ = _typescript_source_refs(repo, path, path.read_text(encoding="utf-8"))
            except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
                found.add(path.resolve())
                continue
            if "vitest" in imports:
                found.add(path.resolve())
    return found


def vitest_import_coverage(repo: Path) -> set[Path]:
    covered: set[Path] = set()
    for entry in discover_vitest_test_files(repo):
        covered.update(imported_paths(repo, entry) - {IMPORT_SCAN_FAILED})
    return covered


def workflow_test_coverage(repo: Path, manifests: list[PackageManifest], steps: list[WorkflowStep]) -> set[Path]:
    """Resolve node --test workflow entry points, npm test scripts, and their imports."""
    manifest_by_dir = {manifest.path.parent.resolve(): manifest for manifest in manifests}
    entries: set[Path] = set()

    def add_node_test_paths(tokens: list[str], cwd: Path) -> None:
        try:
            test_index = tokens.index("--test")
        except ValueError:
            return
        paths = [token for token in tokens[test_index + 1 :] if not token.startswith("-")]
        if not paths:
            entries.update(discover_node_test_files(cwd))
            return
        for value in paths:
            pattern = value if Path(value).is_absolute() else str(cwd / value)
            for match in glob.glob(pattern, recursive=True):
                path = Path(match).resolve()
                try:
                    path.relative_to(repo)
                except ValueError:
                    continue
                if path.is_file():
                    entries.add(path)

    def scan_command(command: str, cwd: Path, seen_scripts: set[tuple[Path, str]]) -> None:
        active_cwd = cwd
        for segment in re.split(r"&&|\|\||;|\n", command):
            try:
                tokens = shlex.split(segment)
            except ValueError:
                continue
            if not tokens:
                continue
            if Path(tokens[0]).name == "cd" and len(tokens) > 1:
                next_cwd = (active_cwd / tokens[1]).resolve()
                if next_cwd.is_dir():
                    active_cwd = next_cwd
                continue
            for index, token in enumerate(tokens):
                if Path(token).name in {"node", "nodejs"}:
                    add_node_test_paths(tokens[index + 1 :], active_cwd)
                    break
                if Path(token).name != "npm":
                    continue
                prefix: str | None = None
                cursor = index + 1
                while cursor < len(tokens):
                    if tokens[cursor] == "--prefix" and cursor + 1 < len(tokens):
                        prefix = tokens[cursor + 1]
                        cursor += 2
                    elif tokens[cursor] == "run" and cursor + 1 < len(tokens):
                        script_dir = (active_cwd / prefix).resolve() if prefix else active_cwd
                        manifest = manifest_by_dir.get(script_dir)
                        script_name = tokens[cursor + 1]
                        key = (script_dir, script_name)
                        if manifest and script_name in manifest.scripts and key not in seen_scripts:
                            seen_scripts.add(key)
                            scan_command(manifest.scripts[script_name], script_dir, seen_scripts)
                        break
                    elif tokens[cursor] == "test":
                        script_dir = (active_cwd / prefix).resolve() if prefix else active_cwd
                        manifest = manifest_by_dir.get(script_dir)
                        key = (script_dir, "test")
                        if manifest and "test" in manifest.scripts and key not in seen_scripts:
                            seen_scripts.add(key)
                            scan_command(manifest.scripts["test"], script_dir, seen_scripts)
                        break
                    else:
                        cursor += 1

    for step in steps:
        if not step.command.startswith("__UNAVAILABLE__:"):
            scan_command(step.command, repo, set())
    covered: set[Path] = set()
    for entry in entries:
        paths = imported_paths(repo, entry)
        if IMPORT_SCAN_FAILED not in paths:
            covered.update(paths)
    return covered


def affected_node_tests(repo: Path, changed: list[str], covered: set[Path]) -> set[Path]:
    changed_paths = {((repo / name).resolve()) for name in changed}
    candidates = discover_node_test_files(repo)
    candidates.update(
        path for path in changed_paths if TEST_FILE_RE.search(path.name) and is_node_test_file(path)
    )
    selected: set[Path] = set()
    for candidate in candidates:
        if candidate in covered:
            continue
        dependencies = imported_paths(repo, candidate)
        # Keep an import-scan failure local to the test whose graph failed;
        # unrelated tests must not widen the entire affected selection.
        # supervisor 2026-11-08 (deep review): a test whose import scan failed is SELECTED (fail closed), never silently dropped
        if candidate in changed_paths or IMPORT_SCAN_FAILED in dependencies or (dependencies - {IMPORT_SCAN_FAILED}) & changed_paths:
            selected.add(candidate)
    return selected


def affected_007g_smoke(repo: Path, changed: list[str]) -> bool:
    smoke = repo / SEVEN_G_SMOKE
    if not smoke.is_file():
        return False
    changed_paths = {(repo / name).resolve() for name in changed}
    paths = imported_paths(repo, smoke)
    return IMPORT_SCAN_FAILED in paths or bool((paths - {IMPORT_SCAN_FAILED}) & changed_paths)
