"""Check formatting on Python lines added by a candidate diff."""

import argparse
import ast
import io
import os
import re
import signal
import subprocess
import sys
import threading
import tokenize
import warnings
from pathlib import Path


MAX_SOURCE_BYTES = 1_048_576
MAX_GIT_OUTPUT = 4 * 1_048_576
GIT_TIMEOUT = 10
INSPECT_ERROR = "format_guard: cannot inspect Python diff\n"
HUNK_RE = re.compile(rb"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@.*")


class InspectError(Exception):
    """A source tree or Git command could not be inspected safely."""


def _git(root, args, literal=False):
    command = ["git", "--no-replace-objects"]
    if literal:
        command.append("--literal-pathspecs")
    process = subprocess.Popen(
        [*command, *args],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    output = {"stdout": bytearray(), "stderr": bytearray()}
    overflow = threading.Event()

    def drain(name, pipe):
        while True:
            chunk = pipe.read(65536)
            if not chunk:
                return
            used = sum(len(value) for value in output.values())
            if used + len(chunk) > MAX_GIT_OUTPUT:
                overflow.set()
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                return
            output[name].extend(chunk)

    readers = [
        threading.Thread(target=drain, args=("stdout", process.stdout), daemon=True),
        threading.Thread(target=drain, args=("stderr", process.stderr), daemon=True),
    ]
    for reader in readers:
        reader.start()
    try:
        process.wait(timeout=GIT_TIMEOUT)
    except subprocess.TimeoutExpired as error:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()
        for reader in readers:
            reader.join()
        process.stdout.close()
        process.stderr.close()
        raise InspectError from error
    for reader in readers:
        reader.join()
    process.stdout.close()
    process.stderr.close()
    if overflow.is_set() or process.returncode != 0:
        raise InspectError
    return bytes(output["stdout"])


def _changed_paths(root, base, head):
    raw = _git(
        root,
        ["diff", "--name-only", "-z", "--diff-filter=d", "--no-renames", f"{base}..{head}", "--", "*.py"],
    )
    names = [os.fsdecode(item) for item in raw.split(b"\0") if item]
    records = _git(
        root,
        ["diff", "--numstat", "-z", "--diff-filter=d", "--no-renames", f"{base}..{head}", "--", "*.py"],
    )
    if b"-\t-\t" in records:
        for record in records.split(b"\0"):
            if record.startswith(b"-\t-\t"):
                raise InspectError
    return names


def _added_lines(diff):
    lines = set()
    for raw in diff.splitlines():
        match = HUNK_RE.fullmatch(raw)
        if match is None:
            if raw.startswith(b"@@"):
                raise InspectError
            continue
        start = int(match.group(3))
        count = int(match.group(4) or "1")
        lines.update(range(start, start + count))
    return lines


def _source(root, head, path):
    relative = Path(path)
    if relative.is_absolute() or not relative.is_relative_to(Path(".")):
        raise InspectError
    entry = _git(root, ["ls-tree", "-z", head, "--", path], literal=True)
    records = [part for part in entry.split(b"\0") if part]
    if len(records) != 1:
        raise InspectError
    metadata = records[0].split(b"\t", 1)[0].split()
    if len(metadata) != 3 or metadata[0] not in (b"100644", b"100755") or metadata[1] != b"blob":
        raise InspectError
    raw = _git(root, ["show", f"{head}:{path}"])
    if len(raw) > MAX_SOURCE_BYTES or b"\0" in raw or raw.startswith(b"\xef\xbb\xbf"):
        raise InspectError
    try:
        encoding, _ = tokenize.detect_encoding(io.BytesIO(raw).readline)
        if encoding.lower().replace("_", "-") not in ("utf-8", "utf-8-sig"):
            raise InspectError
        text = raw.decode("utf-8", errors="strict")
    except (SyntaxError, UnicodeDecodeError, LookupError) as error:
        raise InspectError from error
    return text


def _suites(tree):
    for node in ast.walk(tree):
        for field in ("body", "orelse", "finalbody"):
            if isinstance(node, ast.ExceptHandler) and field == "body":
                continue
            if isinstance(node, ast.match_case) and field == "body":
                continue
            body = getattr(node, field, None)
            if isinstance(body, list) and body:
                yield body
        handlers = getattr(node, "handlers", None)
        if handlers:
            for handler in handlers:
                yield handler.body
        cases = getattr(node, "cases", None)
        if cases:
            for case in cases:
                yield case.body


def _inline_lines(tree, source):
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    colons = {}
    for token in tokens:
        if token.type == tokenize.OP and token.string == ":":
            colons.setdefault(token.start[0], []).append(token.end[1])
    inline = set()
    for body in _suites(tree):
        first = body[0]
        line = first.lineno
        if any(position <= first.col_offset for position in colons.get(line, [])):
            inline.add(line)
    return inline, tokens


def _findings(path, source, changed):
    lines = source.split("\n")
    width = {number for number in changed if len(lines[number - 1].removesuffix("\r")) > 120}
    try:
        tree = ast.parse(source, filename=path)
        inline, tokens = _inline_lines(tree, source)
    except (SyntaxError, tokenize.TokenError, IndentationError) as error:
        raise InspectError from error
    bad = width | (inline & changed)
    for token in tokens:
        if token.type == tokenize.OP and token.string == ";" and token.start[0] in changed:
            bad.add(token.start[0])
    return [(number, lines[number - 1].removesuffix("\r")) for number in sorted(bad)]


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--git-root", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    args = parser.parse_args(argv)
    if not args.base or not args.head:
        sys.stderr.write(INSPECT_ERROR)
        return 2
    findings = []
    try:
        root = Path(args.git_root)
        paths = _changed_paths(root, args.base, args.head)
        for path in paths:
            diff = _git(
                root,
                ["diff", "--no-ext-diff", "--no-color", "--no-textconv", "--no-renames", "--unified=0",
                 "--inter-hunk-context=0", f"{args.base}..{args.head}", "--", path],
                literal=True,
            )
            changed = _added_lines(diff)
            source = _source(root, args.head, path)
            with warnings.catch_warnings(record=True):
                warnings.simplefilter("always", SyntaxWarning)
                rows = _findings(path, source, changed)
            findings.extend((path, number, text) for number, text in rows)
    except (InspectError, OSError, ValueError, RecursionError, MemoryError):
        sys.stderr.write(INSPECT_ERROR)
        return 2
    output = "".join(
        f"{path}:{number}: {text}\n"
        for path, number, text in sorted(findings, key=lambda item: (item[0], item[1]))
    )
    try:
        output.encode(sys.stdout.encoding or "utf-8", errors="strict")
    except UnicodeEncodeError:
        sys.stderr.write(INSPECT_ERROR)
        return 2
    sys.stdout.write(output)
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
