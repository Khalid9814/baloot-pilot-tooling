"""Validate the lifecycle transition ledger without importing referenced tests."""
# LIBRARY_ADMISSION: Bounded no-follow source reads | repo:sup/scope_production/storage.py#read_regular |
#   read_regular(path, limit) | storage.py API, checked 2026-12-04 | sup/engine/transitions.py
# LIBRARY_ADMISSION: Markdown row parsing and raw widths |
#   repo:sup/engine/tooling_testgate.py#_markdown_with_raw_cell_counts |
#   _markdown_with_raw_cell_counts().parse(text), table token meta raw_cell_counts |
#   tooling_testgate.py API, checked 2026-12-04 | sup/engine/transitions.py
# LIBRARY_ADMISSION: Python test syntax inspection | ast |
#   ast.parse, ast.iter_child_nodes, AST node classes and fields |
#   Python 3.12 Library Reference, ast, checked 2026-12-04 |
#   sup/engine/transitions.py
# LIBRARY_ADMISSION: Transition test id grammar | re |
#   re.compile, Pattern.fullmatch | Python 3.12 Library Reference, re, checked 2026-12-04 |
#   sup/engine/transitions.py
# LIBRARY_ADMISSION: Relative source paths | pathlib |
#   Path, Path.resolve, Path.parents, PurePosixPath, PurePosixPath.parts, |
#   PurePosixPath.is_absolute |
#   Python 3.12 Library Reference, pathlib, checked 2026-12-04 | sup/engine/transitions.py
# LIBRARY_ADMISSION: UTF-8 source decoding | bytes |
#   bytes.decode('utf-8', errors='strict') | Python 3.12 Library Reference, codecs, checked 2026-12-04 |
#   sup/engine/transitions.py

import ast
import re
import sys
from pathlib import Path, PurePosixPath

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
try:
    from scope_production.storage import read_regular
finally:
    sys.path.pop(0)

from sup.engine.tooling_testgate import _markdown_with_raw_cell_counts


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
    path = PurePosixPath(relative)
    if path.is_absolute() or any(part in ("", ".", "..") for part in relative.split("/")):
        raise OSError(f"cannot read {label}: {relative}")
    try:
        data = read_regular(Path(root).joinpath(*path.parts), cap)
        return data.decode("utf-8", errors="strict")
    except (OSError, UnicodeError, ValueError):
        raise OSError(f"cannot read {label}: {relative}") from None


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
        for node in ast.iter_child_nodes(tree)
    )
    for node in ast.iter_child_nodes(tree):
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
    tokens = _markdown_with_raw_cell_counts().parse(normalized)
    tables = [i for i, token in enumerate(tokens) if token.type == "table_open"]
    if len(tables) != 1:
        return ["transition table missing or malformed"]
    table_index = tables[0]
    table_end = next((i for i in range(table_index + 1, len(tokens)) if tokens[i].type == "table_close"), -1)
    rows = [token for token in tokens[table_index + 1:table_end] if token.type == "tr_open"]
    raw_cell_counts = tokens[table_index].meta.get("raw_cell_counts", [])
    if len(rows) < 2 or len(rows) != len(raw_cell_counts) or any(
        token.map is None or count != 8 for token, count in zip(rows, raw_cell_counts)
    ):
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
    for identifier in sorted(required):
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
        missing = False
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
                missing = True
                break
        if not valid and not missing:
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
