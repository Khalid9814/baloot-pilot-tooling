"""Deterministic policy checks for a pinned writer candidate tree."""

import argparse
from dataclasses import dataclass
import importlib.util
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


ENGINE_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ENGINE_ROOT))
from sup.checks import size_guard
from sup.engine import diff_size, static_format

GATE_VERSION = "writer-selfgate-1"
OBJECT_ID = re.compile(r"[0-9a-f]{40}")


@dataclass(frozen=True)
class CheckResult:
    check: str
    passed: bool
    diagnostic: str
    commit: str
    base: str
    tree: str
    gate_version: str


def _result(name, passed, diagnostic, commit, base, tree):
    return CheckResult(name, passed, _one_line(diagnostic), commit, base, tree, GATE_VERSION)


def _one_line(value):
    return " ".join(str(value).split())


def _git(root, *args, timeout=30, env=None):
    environment = os.environ.copy()
    if env:
        environment.update(env)
    environment["GIT_NO_REPLACE_OBJECTS"] = "1"
    return subprocess.run(
        ["git", "-C", str(root), *args], capture_output=True, timeout=timeout,
        check=False, env=environment,
    )


def _pins(root, commit, base, tree):
    if not all(OBJECT_ID.fullmatch(value) for value in (commit, base, tree)):
        return False, "malformed object id"
    for object_id, expected_type, label in (
        (commit, "commit", "candidate"),
        (base, "commit", "base"),
        (tree, "tree", "tree pin"),
    ):
        try:
            result = _git(root, "cat-file", "-t", object_id)
        except (OSError, subprocess.TimeoutExpired):
            return False, f"{label} is not a {expected_type}"
        actual_type = result.stdout.decode("ascii", "replace").strip()
        if result.returncode or actual_type != expected_type:
            return False, f"{label} is not a {expected_type}"
    try:
        result = _git(root, "show", "-s", "--format=%P %T", commit)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, _one_line(error) or "could not inspect commit"
    if result.returncode:
        return False, _one_line(result.stderr.decode("utf-8", "replace")) or "commit unavailable"
    fields = result.stdout.decode("ascii", "replace").strip().split()
    if len(fields) != 2:
        return False, "candidate is not a single-parent commit"
    parent, candidate_tree = fields
    if parent != base:
        return False, "candidate parent does not match base"
    if candidate_tree != tree:
        return False, "candidate tree does not match tree pin"
    return True, ""


def _export(root, tree, destination):
    pending = [(tree, "")]
    entries = []
    paths = set()
    seen_paths = set()
    while pending:
        tree_id, prefix = pending.pop()
        listing = _git(root, "ls-tree", "-z", tree_id)
        if listing.returncode:
            raise RuntimeError(_one_line(listing.stderr.decode("utf-8", "replace")) or "candidate export failed")
        for record in listing.stdout.split(b"\0"):
            if not record:
                continue
            metadata, separator, encoded_path = record.partition(b"\t")
            fields = metadata.split()
            name = os.fsdecode(encoded_path)
            if (not separator or len(fields) != 3 or not name or "/" in name or
                    name in (".", "..", ".git")):
                raise RuntimeError("candidate tree path is unsafe")
            mode, kind, object_id = fields
            full_name = prefix + name
            if full_name in seen_paths:
                raise RuntimeError("candidate tree contains a duplicate path")
            seen_paths.add(full_name)
            if kind == b"tree" and mode in (b"40000", b"040000"):
                pending.append((object_id.decode("ascii"), full_name + "/"))
            else:
                paths.add(full_name)
                entries.append((Path(full_name), mode, kind, object_id))
    for path, _mode, _kind, _object_id in entries:
        if any(str(path) == str(parent) or str(path).startswith(str(parent) + os.sep)
               for parent in paths if parent != str(path)):
            raise RuntimeError("candidate tree path has an entry ancestor")
        if any(str(parent).startswith(str(path) + os.sep) for parent in paths):
            raise RuntimeError("candidate tree path has an entry ancestor")
    export_root = destination.resolve(strict=True)
    for path, mode, kind, object_id in entries:
        target = export_root / path
        current = export_root
        for part in path.parts[:-1]:
            current = current / part
            try:
                parent_mode = current.lstat().st_mode
            except FileNotFoundError:
                current.mkdir()
                parent_mode = current.lstat().st_mode
            if not stat.S_ISDIR(parent_mode):
                raise RuntimeError("candidate tree path has a non-directory ancestor")
        content = _git(root, "cat-file", "blob", object_id.decode("ascii"))
        if content.returncode:
            raise RuntimeError(_one_line(content.stderr.decode("utf-8", "replace")) or "candidate blob unavailable")
        if mode == b"120000" and kind == b"blob":
            os.symlink(os.fsdecode(content.stdout), target)
        elif mode in (b"100644", b"100755") and kind == b"blob":
            descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(descriptor, "wb") as output:
                output.write(content.stdout)
            target.chmod(0o755 if mode == b"100755" else 0o644)
        else:
            raise RuntimeError("candidate tree contains an unsupported entry")


def _catalog_check(export):
    catalog = export
    try:
        for part in ("sup", "engine", "rule_cards", "catalog.json"):
            catalog = catalog / part
            mode = catalog.lstat().st_mode
            if part != "catalog.json" and not stat.S_ISDIR(mode):
                raise ValueError("catalog path has a non-directory ancestor")
        if not stat.S_ISREG(catalog.lstat().st_mode):
            raise ValueError("catalog is not a regular file")
        test_path = ENGINE_ROOT / "sup/tests/test_rule_cards_catalog.py"
        spec = importlib.util.spec_from_file_location("writer_selfgate_catalog_test", test_path)
        if spec is None or spec.loader is None:
            raise ImportError("trusted catalog test unavailable")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.CATALOG_PATH
        module.CATALOG_PATH = catalog
        try:
            test_case = module.RuleCardCatalog("test_catalog_bytes_and_digest_are_pinned")
            test_case.test_catalog_bytes_and_digest_are_pinned()
        finally:
            module.CATALOG_PATH = original
    except AssertionError as error:
        return False, "catalog byte/fingerprint mismatch: " + " | ".join(str(error).splitlines())
    except Exception as error:
        return False, "catalog byte/fingerprint mismatch: " + (_one_line(error) or type(error).__name__)
    return True, ""


def _run_gate(git_root, commit, base, tree):
    try:
        root = Path(git_root).resolve(strict=True)
        check = _git(root, "rev-parse", "--is-inside-work-tree")
        if not root.is_dir() or check.returncode or check.stdout.strip() != b"true":
            raise ValueError("git root is not a repository")
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        raise ValueError(_one_line(error) or "invalid Git root") from error
    passed, diagnostic = _pins(root, commit, base, tree)
    results = [_result("pins", passed, diagnostic, commit, base, tree)]
    if not passed:
        return results
    try:
        whitespace = _git(root, "diff", "--check", base, tree)
        lines = [line for line in whitespace.stdout.decode("utf-8", "replace").splitlines()
                 if line and not line.startswith("+")]
        if whitespace.returncode in (1, 2) and lines:
            result = False, "git diff --check: " + " | ".join(lines)
        elif whitespace.returncode == 0 and not lines:
            result = True, ""
        else:
            reason = _one_line(whitespace.stderr.decode("utf-8", "replace")) or "unexpected git status"
            result = False, "git diff --check: could not inspect diff: " + reason
    except Exception as error:
        result = False, "git diff --check: could not inspect diff: " + (_one_line(error) or type(error).__name__)
    results.append(_result("whitespace", *result, commit, base, tree))
    try:
        code, message = static_format.check(root, base, tree)
        if code == 0:
            result = True, ""
        elif code == 1:
            result = False, _one_line(message)
        else:
            result = False, "python format guard could not inspect the diff"
    except Exception as error:
        result = False, "python format helper failed: " + (_one_line(error) or type(error).__name__)
    results.append(_result("format", *result, commit, base, tree))
    with tempfile.TemporaryDirectory(prefix="writer-selfgate-") as temporary:
        export = Path(temporary) / "tree"
        export.mkdir()
        s12_errors = []
        cap_errors = []
        try:
            _export(root, tree, export)
            try:
                s12_errors, _report = size_guard.check(export, base, git_root=root)
            except Exception as error:
                s12_errors = ["helper failed: " + (_one_line(error) or type(error).__name__)]
            try:
                measured = diff_size.measure_diff(root, base, tree)
                cap_errors = measured["failures"]
            except Exception as error:
                cap_errors = ["helper failed: " + (_one_line(error) or type(error).__name__)]
        except Exception as error:
            s12_errors = ["helper failed: " + (_one_line(error) or type(error).__name__)]
        parts = []
        if s12_errors:
            parts.append("S12: " + " | ".join(map(_one_line, s12_errors)))
        if cap_errors:
            parts.append("caps: " + " | ".join(map(_one_line, cap_errors)))
        results.append(_result("size", not parts, "; ".join(parts), commit, base, tree))
        passed, diagnostic = _catalog_check(export)
        results.append(_result("catalog", passed, diagnostic, commit, base, tree))
    return results


def run_gate(git_root, commit, base, tree):
    previous = os.environ.get("GIT_NO_REPLACE_OBJECTS")
    os.environ["GIT_NO_REPLACE_OBJECTS"] = "1"
    try:
        return _run_gate(git_root, commit, base, tree)
    finally:
        if previous is None:
            os.environ.pop("GIT_NO_REPLACE_OBJECTS", None)
        else:
            os.environ["GIT_NO_REPLACE_OBJECTS"] = previous


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--git-root", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--tree", required=True)
    args = parser.parse_args(argv)
    try:
        results = run_gate(args.git_root, args.commit, args.base, args.tree)
    except ValueError as error:
        sys.stderr.write((_one_line(error) or "invalid Git root") + "\n")
        return 2
    failures = [row for row in results if not row.passed]
    for row in failures:
        sys.stdout.write(f"{row.check}: {row.diagnostic}\n")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
