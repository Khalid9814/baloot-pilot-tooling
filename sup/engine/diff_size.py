#!/usr/bin/env python3
"""Measure added lines and touched-file sizes for a tooling-pilot candidate."""

import json
import os
import pathlib
import re
import subprocess
import sys


# Explicit non-code suffixes cover tracked documents, data, and configuration.
# Unknown suffixes and extensionless paths fail closed as production code.
NON_CODE_SUFFIXES = frozenset(
    {
        ".before",
        ".diff",
        ".env",
        ".in",
        ".json",
        ".log",
        ".md",
        ".patch",
        ".restore",
        ".service",
        ".timer",
        ".tsv",
        ".txt",
        ".yaml",
        ".yml",
    }
)

# Comment syntax by file type; an absent entry uses '#' for unknown files.
COMMENT_MARKERS = {
    ".cjs": "//",
    ".dart": "//",
    ".js": "//",
    ".mjs": "//",
    ".ps1": "#",
    ".py": "#",
    ".sh": "#",
}


def classify_path(path):
    """Classify a diff path as test, production, or explicit non-code."""
    if path.startswith("sup/tests/"):
        return "test"
    suffix = pathlib.PurePosixPath(path).suffix.lower()
    if suffix in NON_CODE_SUFFIXES:
        return "non-code"
    return "production"


def _comment_marker(path):
    suffix = pathlib.PurePosixPath(path).suffix.lower()
    return COMMENT_MARKERS.get(suffix, "#").encode("ascii")


GIT_CONFIG = (
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "diff.renames=false",
)


class MeasurementError(ValueError):
    """Git did not provide a complete, well-formed text diff measurement."""


def _git(repository, *args, input_data=None):
    command = ["git", "-C", str(repository), *GIT_CONFIG, *args]
    result = subprocess.run(
        command,
        check=False,
        input=input_data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise MeasurementError(f"git measurement failed: {detail or result.returncode}")
    return result.stdout


def merge_base(repository, candidate, base_ref):
    """Resolve the common ancestor for aggregate PR measurements."""
    value = _git(repository, "merge-base", str(candidate), str(base_ref)).decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", value):
        raise MeasurementError("malformed git merge-base output")
    return value


def repair_base(repository, candidate, metadata_path):
    """Resolve a needs-fix PR base from its recorded target branch."""
    metadata = json.loads(pathlib.Path(metadata_path).read_text(encoding="utf-8"))
    base_ref = metadata.get("baseRefName")
    if (
        not isinstance(base_ref, str)
        or not re.fullmatch(r"[A-Za-z0-9._/-]+", base_ref)
        or ".." in base_ref.split("/")
    ):
        raise MeasurementError("PR base branch unavailable")
    ref_path = f"refs/remotes/origin/{base_ref}"
    try:
        _git(repository, "fetch", "--no-tags", "origin", f"+refs/heads/{base_ref}:{ref_path}")
        _git(repository, "rev-parse", "--verify", f"{ref_path}^{{commit}}")
    except MeasurementError:
        if not _git(repository, "rev-parse", "--is-shallow-repository").strip() == b"true":
            try:
                _git(repository, "rev-parse", f"{candidate}^")
            except MeasurementError:
                return "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
        raise MeasurementError("PR base branch unavailable")
    if _git(repository, "rev-parse", "--is-shallow-repository").strip() == b"true":
        _git(repository, "fetch", "--no-tags", "--unshallow", "origin", base_ref)
    return merge_base(repository, candidate, ref_path)


def _numstat(repository, base, candidate):
    raw = _git(
        repository,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--numstat",
        "-z",
        str(base),
        str(candidate),
    )
    rows = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        fields = record.split(b"\t", 2)
        if len(fields) != 3 or fields[2] in rows:
            raise MeasurementError("malformed or duplicate git numstat output")
        if fields[0] == b"-" and fields[1] == b"-":
            raise MeasurementError("binary file in the change")
        try:
            added = int(fields[0])
            deleted = int(fields[1])
            path = fields[2].decode("utf-8", errors="strict")
        except (ValueError, UnicodeDecodeError) as exc:
            raise MeasurementError("binary or malformed git numstat output") from exc
        if (
            (added is not None and added < 0)
            or (deleted is not None and deleted < 0)
            or not path
            or path.startswith("/")
        ):
            raise MeasurementError("malformed git numstat path or count")
        rows[path] = added, deleted
    return rows


def _candidate_blobs(repository, candidate):
    raw = _git(
        repository,
        "ls-tree",
        "-r",
        "-z",
        "--full-tree",
        str(candidate),
    )
    blobs = {}
    for record in raw.split(b"\0"):
        if not record:
            continue
        metadata, separator, encoded_path = record.partition(b"\t")
        fields = metadata.split()
        if not separator or len(fields) != 3:
            raise MeasurementError("malformed candidate tree listing")
        mode, kind, oid = fields
        try:
            path = encoded_path.decode("utf-8", errors="strict")
            object_id = oid.decode("ascii")
        except UnicodeDecodeError as exc:
            raise MeasurementError("malformed candidate tree path") from exc
        if path in blobs or not path:
            raise MeasurementError("duplicate or empty candidate tree path")
        blobs[path] = object_id if kind == b"blob" else None
    return blobs


def _export_ignored_paths(repository, candidate, paths):
    raw = _git(
        repository,
        "check-attr",
        "-z",
        f"--source={candidate}",
        "export-ignore",
        "--stdin",
        input_data=b"".join(path.encode("utf-8") + b"\0" for path in paths),
    )
    fields = raw.split(b"\0")
    if not fields or fields.pop() != b"" or len(fields) != len(paths) * 3:
        raise MeasurementError("malformed git check-attr output")
    rows = zip(paths, fields[::3], fields[1::3], fields[2::3], strict=True)
    rows = list(rows)
    if any(path.encode("utf-8") != observed or attribute != b"export-ignore"
           for path, observed, attribute, _ in rows):
        raise MeasurementError("git check-attr paths disagree with candidate")
    if any(value not in (b"set", b"unset", b"unspecified") for _, _, _, value in rows):
        raise MeasurementError("malformed git check-attr value")
    return {path for path, _, _, value in rows if value == b"set"}


def _added_logic(repository, base, candidate, expected):
    raw = _git(
        repository,
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--no-color",
        "--unified=0",
        str(base),
        str(candidate),
    )
    current_path = None
    in_hunk = False
    observed = {}
    production = 0
    for line in raw.splitlines():
        if line.startswith(b"diff --git "):
            current_path = None
            in_hunk = False
            continue
        if not in_hunk and line.startswith(b"+++ "):
            if line == b"+++ /dev/null":
                current_path = None
                continue
            prefix = b"+++ b/"
            if not line.startswith(prefix):
                raise MeasurementError("malformed unified diff path")
            try:
                current_path = line[len(prefix):].decode("utf-8", errors="strict")
            except UnicodeDecodeError as exc:
                raise MeasurementError("malformed unified diff path") from exc
            if current_path.startswith('"') or "\n" in current_path:
                raise MeasurementError("quoted or malformed unified diff path")
            observed.setdefault(current_path, 0)
            continue
        if line.startswith(b"@@ "):
            in_hunk = True
            continue
        if in_hunk and line.startswith(b"+"):
            if current_path is None:
                raise MeasurementError("added line has no candidate path")
            observed[current_path] += 1
            classification = classify_path(current_path)
            if classification == "production":
                content = line[1:].strip()
                if content and not content.startswith(_comment_marker(current_path)):
                    production += 1
    expected_added = {path: added for path, (added, _) in expected.items() if added}
    if {path: count for path, count in observed.items() if count} != expected_added:
        raise MeasurementError("unified diff paths disagree with numstat output")
    return production


def measure_diff(repository, base, candidate):
    """Return owner-cap measurements for a base and candidate Git tree."""
    root = pathlib.Path(repository).resolve(strict=True)
    counts = _numstat(root, base, candidate)
    added_lines = sum(added for added, _ in counts.values())
    changed_lines = sum(added + deleted for added, deleted in counts.values())
    test_lines = sum(
        added
        for path, (added, _) in counts.items()
        if path.startswith("sup/tests/")
    )
    production_lines = _added_logic(root, base, candidate, counts)
    blobs = _candidate_blobs(root, candidate)
    ignored_paths = _export_ignored_paths(root, candidate, sorted(counts))
    touched_sizes = {}
    for path in counts:
        if counts[path][0] and path not in blobs:
            raise MeasurementError(f"candidate tree omitted added path: {path}")
        object_id = blobs.get(path)
        if object_id is None:
            if path in blobs:
                raise MeasurementError(f"touched candidate path is not a regular blob: {path}")
            continue
        content = _git(root, "cat-file", "blob", object_id)
        touched_sizes[path] = len(content.splitlines()) if content else 0

    failures = []
    for name, measured, limit, passes in (
        ("production", production_lines, 400, production_lines <= 400),
        ("tests", test_lines, 800, test_lines <= 800),
        ("total", added_lines, 1499, added_lines < 1500),
    ):
        if not passes:
            failures.append(f"{name}: {measured} (limit {limit})")
    oversized = sorted(
        path for path, size in touched_sizes.items()
        if size > 600 and path not in ignored_paths
    )
    if oversized:
        failures.append(
            "touched file: "
            + ", ".join(f"{path} has {touched_sizes[path]} lines (limit 600)" for path in oversized)
        )
    return {
        "production_added_logic": production_lines,
        "test_added_lines": test_lines,
        "total_added_lines": added_lines,
        "total_changed_lines": changed_lines,
        "file_count": len(counts),
        "touched_file_lines": touched_sizes,
        "failures": failures,
    }


def write_task_result(path, elapsed, changed, added, file_count, outcome, reason, pr_url):
    row = {
        "elapsed_seconds": int(elapsed),
        "changed_lines": int(changed),
        "added_lines": int(added),
        "file_count": int(file_count),
        "outcome": outcome,
    }
    if reason:
        row["reason"] = reason
    if pr_url:
        row["pr_url"] = pr_url
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(row, output, separators=(",", ":"))
        output.write("\n")


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    if arguments and arguments[0] == "repair-base":
        if len(arguments) != 4:
            print("usage: diff_size.py repair-base REPOSITORY CANDIDATE METADATA", file=sys.stderr)
            return 2
        try:
            print(repair_base(*arguments[1:]))
        except (OSError, ValueError, MeasurementError) as exc:
            print(f"PR base resolution refused: {exc}", file=sys.stderr)
            return 1
        return 0
    if arguments and arguments[0] == "merge-base":
        if len(arguments) != 4:
            print("usage: diff_size.py merge-base REPOSITORY CANDIDATE BASE_REF", file=sys.stderr)
            return 2
        try:
            print(merge_base(*arguments[1:]))
        except (OSError, MeasurementError) as exc:
            print(f"git merge-base refused: {exc}", file=sys.stderr)
            return 1
        return 0
    if arguments and arguments[0] == "task-result":
        if len(arguments) != 9:
            print(
                "usage: diff_size.py task-result PATH ELAPSED CHANGED ADDED FILES OUTCOME REASON PR_URL",
                file=sys.stderr,
            )
            return 2
        try:
            write_task_result(*arguments[1:])
        except (OSError, ValueError) as exc:
            print(f"task result write failed: {exc}", file=sys.stderr)
            return 1
        return 0
    if len(arguments) not in (3, 4):
        print("usage: diff_size.py REPOSITORY BASE CANDIDATE [TOTAL_OVERRIDE]", file=sys.stderr)
        return 2
    try:
        result = measure_diff(*arguments[:3])
        override = int(arguments[3]) if len(arguments) == 4 and arguments[3] else None
        if override is not None and not 1 <= override <= 1499:
            raise MeasurementError("PILOT_MAX_DIFF_LINES must be an integer from 1 through 1499")
    except (OSError, MeasurementError) as exc:
        print(f"diff size measurement refused: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"diff size measurement refused: invalid total override: {exc}", file=sys.stderr)
        return 1
    failures = result["failures"]
    if override is not None and result["total_added_lines"] > override:
        failures = [*failures, f"total override: {result['total_added_lines']} (limit {override})"]
    largest = max(result["touched_file_lines"].values(), default=0)
    values = (
        result["total_added_lines"],
        result["total_changed_lines"],
        result["file_count"],
        result["production_added_logic"],
        result["test_added_lines"],
        "; ".join(failures) or "-",
        largest,
    )
    print("\t".join(map(str, values)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
