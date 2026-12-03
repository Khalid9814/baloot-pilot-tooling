"""Validate the lifecycle transition ledger without importing referenced tests."""

import ast
import os
import re
import stat
import sys
from pathlib import PurePosixPath

from markdown_it import MarkdownIt


HEADERS = [
    "id", "transition", "implemented at", "guard / decision", "state read / written",
    "lock / boundary", "regression tests", "coverage note",
]
LEDGER_CAP = 262144
TEST_CAP = 524288
TEST_ID = re.compile(
    r"sup\.tests\.test_[A-Za-z0-9_]+\.[A-Za-z_][A-Za-z0-9_]*\.test_[A-Za-z0-9_]+\Z"
)


def _read(root, relative, cap, label):
    parts = PurePosixPath(relative).parts
    descriptor = None
    try:
        descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        for part in parts[:-1]:
            next_descriptor = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor
            )
            os.close(descriptor)
            descriptor = next_descriptor
        leaf = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=descriptor
        )
        try:
            if not stat.S_ISREG(os.fstat(leaf).st_mode):
                raise OSError
            chunks = []
            remaining = cap + 1
            while remaining:
                chunk = os.read(leaf, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            data = b"".join(chunks)
            if len(data) > cap:
                raise OSError
            return data.decode("utf-8", errors="strict")
        finally:
            os.close(leaf)
    except (OSError, UnicodeError, ValueError):
        raise OSError(f"cannot read {label}: {relative}") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _section(tokens, lines):
    found = []
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and token.tag == "h2":
            inline = tokens[index + 1] if index + 1 < len(tokens) else None
            if inline and inline.type == "inline" and inline.content == "Required transition ids":
                found.append(index)
    if len(found) != 1:
        return None, "required transition ids section missing or duplicated"
    index = found[0]
    heading_line = tokens[index].map[0] if tokens[index].map else -1
    if heading_line < 0 or lines[heading_line] != "## Required transition ids":
        return None, "required transition ids section missing or duplicated"
    if (
        index + 5 >= len(tokens)
        or tokens[index + 3].type != "paragraph_open"
        or tokens[index + 5].type != "paragraph_close"
    ):
        return None, "required transition id missing or duplicated"
    paragraph = tokens[index + 4]
    if paragraph.type != "inline":
        return None, "required transition id missing or duplicated"
    values = [value.strip() for value in paragraph.content.split(",")]
    if not paragraph.content or any(not value for value in values) or len(set(values)) != len(values):
        return None, "required transition id missing or duplicated"
    return set(values), None


def _cells(line):
    cells = []
    current = []
    escaped = False
    for char in line:
        if char == "|" and not escaped:
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        escaped = char == "\\" and not escaped
        if char != "\\":
            escaped = False
    if current or line.endswith("|"):
        cells.append("".join(current).strip())
    if cells and not cells[0]:
        cells.pop(0)
    if cells and not cells[-1]:
        cells.pop()
    return cells


def _is_testcase(node, imported_testcase):
    for base in node.bases:
        if isinstance(base, ast.Name) and base.id == "TestCase" and imported_testcase:
            return True
        if isinstance(base, ast.Attribute) and base.attr == "TestCase":
            value = base.value
            if isinstance(value, ast.Name) and value.id == "unittest":
                return True
    return False


def _has_test(root, test_id, cache):
    module, class_name, method = test_id.split(".")[2:]
    path = f"sup/tests/{module}.py"
    if path not in cache:
        try:
            source = _read(root, path, TEST_CAP, "transition tests")
            cache[path] = ast.parse(source)
        except (OSError, SyntaxError, ValueError, RecursionError, MemoryError):
            raise OSError(f"cannot read transition tests: {path}") from None
    tree = cache[path]
    imported_testcase = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "unittest"
        and any(alias.name == "TestCase" for alias in node.names)
        for node in tree.body
    )
    for node in tree.body:
        if (
            isinstance(node, ast.ClassDef)
            and node.name == class_name
            and _is_testcase(node, imported_testcase)
        ):
            return any(
                isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and child.name == method
                for child in node.body
            )
    return False


def check_transitions(root, table_path=None, required_ids=None):
    table_path = table_path or "docs/engine/transitions.md"
    try:
        source = _read(root, table_path, LEDGER_CAP, "transition ledger")
    except OSError as error:
        return [str(error)]
    normalized = source.replace("\r\n", "\n")
    lines = normalized.split("\n")
    tokens = MarkdownIt("commonmark").enable("table").parse(normalized)
    tables = [i for i, token in enumerate(tokens) if token.type == "table_open"]
    if len(tables) != 1:
        return ["transition table missing or malformed"]
    table_index = tables[0]
    table_end = next((i for i in range(table_index + 1, len(tokens)) if tokens[i].type == "table_close"), -1)
    rows = [token for token in tokens[table_index + 1:table_end] if token.type == "tr_open"]
    if not rows or any(token.map is None or len(_cells(lines[token.map[0]])) != 8 for token in rows):
        return ["transition table missing or malformed"]
    def row_cells(row):
        position = tokens.index(row)
        end = next(
            index for index in range(position + 1, len(tokens))
            if tokens[index].type in ("tr_open", "table_close")
        )
        return [
            token.content
            for token in tokens[position + 1:end]
            if token.type == "inline"
        ]

    header_cells = row_cells(rows[0])
    if header_cells != HEADERS:
        return ["transition table missing or malformed"]
    declared, error = _section(tokens, lines)
    if error:
        return [error]
    required = set(required_ids) if required_ids is not None else declared
    entries = {}
    test_cache = {}
    diagnostics = []
    for row in rows[1:]:
        inline = row_cells(row)
        if len(inline) != 8:
            return ["transition table missing or malformed"]
        identifier = inline[0].strip()
        if not identifier or identifier in entries:
            return ["transition row id missing or duplicated"]
        entries[identifier] = inline
    for identifier in required:
        if identifier not in entries:
            diagnostics.append(f"required transition missing: {identifier}")
    for identifier, cells in entries.items():
        value = cells[6].strip()
        if not value:
            diagnostics.append(f"transition {identifier} has no regression test or UNCOVERED")
            continue
        if value == "UNCOVERED":
            continue
        candidates = value.split("; ")
        valid = True
        for candidate in candidates:
            test_id = candidate[1:-1] if candidate.startswith("`") and candidate.endswith("`") else candidate
            if not TEST_ID.fullmatch(test_id):
                valid = False
                break
            try:
                exists = _has_test(root, test_id, test_cache)
            except OSError as read_error:
                return [str(read_error)]
            if not exists:
                diagnostics.append(f"transition {identifier} references missing test id: {test_id}")
                valid = False
                break
        if not valid and not any(item.endswith(candidates[0]) and "references missing" in item for item in diagnostics):
            diagnostics.append(f"transition {identifier} has invalid regression test cell: {value}")
    return diagnostics


def main(argv=None):
    arguments = sys.argv[1:] if argv is None else argv
    root = arguments[0] if arguments else "."
    diagnostics = check_transitions(root)
    if diagnostics:
        print("\n".join(diagnostics))
        return 1
    print("transition coverage: pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
