"""Parse named-test requirements and verify them against an immutable tree."""
# LIBRARY_ADMISSION: Markdown table parsing | markdown-it-py@3.0.0 |
#   MarkdownIt.parse, block.ruler.at, table rule's escapedSplit capture |
#   markdown-it-py 3.0.0 Ruler API docs and rules_block/table.py source, checked 2026-11-26 |
#   sup/engine/tooling_testgate.py |
# LIBRARY_ADMISSION: Table rule wrapper | Python 3.12 stdlib types |
#   FunctionType with copied globals |
#   Python 3.12 Library Reference, types, checked 2026-11-26 |
#   sup/engine/tooling_testgate.py |
# LIBRARY_ADMISSION: Python test definition parsing | ast |
#   ast.parse, ast.unparse, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef |
#   Python 3.12 Library Reference, ast, checked 2026-11-26 |
#   sup/engine/tooling_testgate.py |
# LIBRARY_ADMISSION: relative module names | Python 3.12 stdlib importlib.util |
#   importlib.util.resolve_name |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-26 |
#   sup/engine/tooling_testgate.py |
# LIBRARY_ADMISSION: Candidate changed-file inventory and tree reads | repo library_gate._git |
#   injected _git(root, *args) for diff, ls-tree, and show |
#   source receipt sup/engine/library_gate.py current candidate, checked 2026-11-26 |
#   sup/engine/tooling_testgate.py |
import ast
import importlib.util
from pathlib import Path, PurePosixPath
from types import FunctionType

from markdown_it import MarkdownIt
from markdown_it.rules_block.table import escapedSplit as _markdown_escaped_split
from markdown_it.rules_block.table import table as _markdown_table_rule

HEADERS = {'named test', 'required test', 'named test method'}
_GIT = None
_TREE_PATHS = None


def configure_git(git_function, tree_paths=None):
    global _GIT, _TREE_PATHS
    _GIT = git_function
    _TREE_PATHS = tree_paths


def _git(root, *args):
    if _GIT is None:
        raise ValueError('named test Git helper unavailable')
    return _GIT(root, *args)


def _plain(value):
    return ' '.join(value.split())


def _table_rows(tokens, start):
    rows = []
    current = None
    header_flags = []
    source_maps = []
    for token in tokens[start:]:
        if token.type == 'table_close':
            break
        if token.type == 'tr_open':
            current = []
            rows.append(current)
            header_flags.append(False)
            source_maps.append(token.map)
        elif token.type in ('th_open', 'td_open') and current is not None:
            if token.type == 'th_open':
                header_flags[-1] = True
        elif token.type == 'inline' and current is not None:
            current.append(_plain(token.content))
    return rows, header_flags, source_maps


def _markdown_with_raw_cell_counts():
    markdown = MarkdownIt('commonmark').enable('table')

    def capture_table_cells(state, start_line, end_line, silent):
        raw_cell_counts = []

        def capture_split(line):
            cells = _markdown_escaped_split(line)
            count = len(cells)
            if cells and cells[0] == '':
                count -= 1
            if cells and cells[-1] == '':
                count -= 1
            raw_cell_counts.append(count)
            return cells

        table_globals = _markdown_table_rule.__globals__.copy()
        table_globals['escapedSplit'] = capture_split
        table_rule = FunctionType(_markdown_table_rule.__code__, table_globals)
        token_start = len(state.tokens)
        matched = table_rule(state, start_line, end_line, silent)
        if matched and not silent:
            state.tokens[token_start].meta = {'raw_cell_counts': raw_cell_counts}
        return matched

    markdown.block.ruler.at('table', capture_table_cells)
    return markdown


def _test_file(value):
    if not value:
        return None
    if '\\' in value or value.startswith('/'):
        raise ValueError('named test malformed file path')
    parts = value.split('/')
    path = PurePosixPath(value)
    if (any(part in ('', '.', '..') for part in parts) or path.is_absolute()
            or not value.startswith('sup/tests/') or not value.endswith('.py')):
        raise ValueError('named test malformed file path')
    return value


def parse_requirements(text):
    markdown = _markdown_with_raw_cell_counts()
    tokens = markdown.parse(text)
    source_lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    tables = []
    index = 0
    while index < len(tokens):
        if tokens[index].type == 'table_open':
            line_map = tokens[index].map
            if (not line_map or line_map[0] < 0 or line_map[1] > len(source_lines)
                    or line_map[0] >= line_map[1]):
                raise ValueError('named test table malformed rows')
            rows, header_flags, source_maps = _table_rows(tokens, index + 1)
            if len(rows) != len(source_maps):
                raise ValueError('named test table malformed rows')
            for source_map in source_maps:
                if (not source_map or source_map[0] < 0
                        or source_map[1] > len(source_lines)
                        or source_map[0] >= source_map[1]):
                    raise ValueError('named test table malformed rows')
            if rows and header_flags[0]:
                normalized = [_plain(cell).casefold() for cell in rows[0]]
                matches = [i for i, cell in enumerate(normalized) if cell in HEADERS]
                if matches:
                    raw_cell_counts = tokens[index].meta.get('raw_cell_counts', [])
                    if (len(rows) != len(raw_cell_counts)
                            or any(count != raw_cell_counts[0]
                                   for count in raw_cell_counts[1:])):
                        raise ValueError('named test table malformed rows')
                    tables.append((rows, matches))
            index += 1
        index += 1
    if not tables:
        return {'status': 'no_named_test_table', 'requirements': []}
    requirements = []
    seen = {}
    for rows, matches in tables:
        if len(rows) < 2:
            raise ValueError('named test table malformed rows')
        if len(matches) != 1:
            raise ValueError('named test table ambiguous')
        test_index = matches[0]
        header = [_plain(cell).casefold() for cell in rows[0]]
        file_columns = [i for i, cell in enumerate(header) if cell in {'test file', 'file'}]
        if len(file_columns) > 1:
            raise ValueError('named test table ambiguous')
        file_index = file_columns[0] if file_columns else None
        for row in rows[1:]:
            if len(row) != len(header):
                raise ValueError('named test table malformed rows')
            value = row[test_index].strip()
            if value.startswith('`') and value.endswith('`') and len(value) >= 2:
                value = value[1:-1]
            existing = value.startswith('existing: ')
            if existing:
                value = value[len('existing: '):]
            parts = value.split('.')
            if len(parts) == 1:
                class_name = None
                method_name = parts[0]
            elif len(parts) == 2:
                class_name, method_name = parts
            else:
                class_name, method_name = '', ''
            if (not method_name.startswith('test') or not method_name.isidentifier()
                    or (class_name is not None and not class_name.isidentifier())):
                raise ValueError('named test table malformed name')
            name = f'{class_name}.{method_name}' if class_name else method_name
            file_value = row[file_index].strip() if file_index is not None else ''
            if file_value.startswith('`') and file_value.endswith('`') and len(file_value) >= 2:
                file_value = file_value[1:-1]
            expected = _test_file(file_value) if file_index is not None else None
            key = name
            if key in seen:
                if seen[key]['file'] != expected:
                    raise ValueError('named test duplicate conflict')
                if seen[key]['existing'] != existing:
                    raise ValueError('named test duplicate conflict')
                continue
            item = {'name': name, 'existing': existing, 'file': expected}
            seen[key] = item
            requirements.append(item)
    return {'status': 'named_test_table', 'requirements': requirements}


def _diff_paths(root, base, candidate):
    raw = _git(root, 'diff', '--name-status', '--no-renames',
                '--ignore-submodules=none', '-z', base, candidate)
    fields = raw.split(b'\0')
    changed = set()
    for index in range(0, len(fields) - 1, 2):
        status = fields[index]
        path = fields[index + 1]
        if not status or not path:
            continue
        if status[:1] in (b'A', b'M'):
            changed.add(path.decode('utf-8'))
    return changed


_MAX_BASE_DEPTH = 12


def _module_name(path):
    parts = PurePosixPath(path).with_suffix('').parts
    return '.'.join(parts[:-1] if parts[-1] == '__init__' else parts)


def _module_imports(tree, module_name):
    imports = {}
    package = module_name
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                local = alias.asname or alias.name.split('.')[0]
                imports[local] = alias.name if alias.asname else local
        elif isinstance(node, ast.ImportFrom):
            prefix = node.module or ''
            if node.level:
                try:
                    prefix = importlib.util.resolve_name(
                        '.' * node.level + prefix, package)
                except ImportError:
                    continue
            if prefix != 'unittest' and not prefix.startswith('sup.tests'):
                continue
            for alias in node.names:
                local = alias.asname or alias.name
                imports[local] = f'{prefix}.{alias.name}'
    return imports


def _resolve_base(node, module, imports, classes):
    name = ast.unparse(node) if isinstance(node, (ast.Name, ast.Attribute)) else None
    if not name:
        return None
    head, dot, tail = name.partition('.')
    target = imports.get(head, module + '.' + head) + ('.' + tail if dot else '')
    return target if target in classes or target in ('object', 'unittest.TestCase') else None


def _class_index(sources):
    classes = {}
    imports = {}
    for path, source in sources.items():
        module = _module_name(path)
        tree = ast.parse(source, filename=path)
        package = module if PurePosixPath(path).name == '__init__.py' else module.rpartition('.')[0]
        imports[module] = _module_imports(tree, package)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                methods = {member.name for member in node.body if
                           isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and member.name.startswith('test')}
                classes[f'{module}.{node.name}'] = {
                    'node': node, 'methods': methods, 'path': path, 'bases': [],
                    'method_paths': {name: path for name in methods}}
    for key, record in classes.items():
        module = key.rpartition('.')[0]
        record['bases'] = [_resolve_base(base, module, imports[module], classes)
                           for base in record['node'].bases]
    return classes


def _test_definitions(classes, key):
    placeholders = {'object': object}
    test_case = type('TestCase', (object,), {})
    placeholders['unittest.TestCase'] = test_case
    records_by_type = {}
    active = set()

    def build(class_key, depth):
        if class_key in placeholders:
            return placeholders[class_key]
        if depth > _MAX_BASE_DEPTH or class_key in active:
            raise ValueError('named test unresolved base')
        record = classes.get(class_key)
        if record is None:
            raise ValueError('named test unresolved base')
        active.add(class_key)
        bases = []
        for base_key in record['bases']:
            if base_key is None:
                raise ValueError('named test unresolved base')
            bases.append(build(base_key, depth + 1))
        active.remove(class_key)
        placeholder = type(record['node'].name, tuple(bases), {})
        placeholders[class_key] = placeholder
        records_by_type[placeholder] = record
        return placeholder

    try:
        placeholder = build(key, 0)
    except (TypeError, ValueError):
        return None
    if test_case not in placeholder.__mro__:
        return None
    methods = {}
    for mro_class in placeholder.__mro__:
        record = records_by_type.get(mro_class)
        if record is None:
            continue
        for name, path in record['method_paths'].items():
            methods.setdefault(name, path)
    return methods


def check(root, base, candidate, issue_path):
    try:
        parsed = parse_requirements(Path(issue_path).read_text(encoding='utf-8'))
    except ValueError as error:
        return {'state': 'refuse', 'source_table_status': 'malformed_named_test_table',
                'requirements': [], 'matching_definitions': [], 'missing': [],
                'refusal_reason': str(error)}
    report = {'state': 'pass', 'source_table_status': parsed['status'],
              'requirements': parsed['requirements'], 'matching_definitions': [],
              'missing': []}
    if parsed['status'] == 'no_named_test_table':
        return report
    changed = _diff_paths(root, base, candidate)
    if _TREE_PATHS is None:
        return {'state': 'refuse', 'source_table_status': parsed['status'],
                'requirements': parsed['requirements'], 'matching_definitions': [],
                'missing': parsed['requirements'],
                'refusal_reason': 'named test tree path helper unavailable'}
    all_files = _TREE_PATHS(root, candidate)
    test_files = {path for path in all_files if path.startswith('sup/tests/')
                  and PurePosixPath(path).name.startswith('test_') and path.endswith('.py')}
    try:
        sources = {}
        for path in sorted(all_files):
            if path.startswith('sup/tests/') and path.endswith('.py'):
                raw = _git(root, 'show', f'{candidate}:{path}')
                source = raw.decode('utf-8-sig')
                try:
                    ast.parse(source, filename=path)
                except SyntaxError as error:
                    return {'state': 'refuse', 'source_table_status': parsed['status'],
                            'requirements': parsed['requirements'],
                            'matching_definitions': report['matching_definitions'],
                            'missing': report['missing'],
                            'refusal_reason': f'named test syntax error {path}: {error}'}
                sources[path] = source
        classes = _class_index(sources)
    except (UnicodeDecodeError, SyntaxError) as error:
        return {'state': 'refuse', 'source_table_status': parsed['status'],
                'requirements': parsed['requirements'],
                'matching_definitions': report['matching_definitions'],
                'missing': report['missing'],
                'refusal_reason': f'named test syntax error: {error}'}
    for requirement in parsed['requirements']:
        eligible = test_files
        if requirement['file']:
            eligible = {path for path in eligible if path == requirement['file']}
        matches = []
        for path in sorted(eligible):
            if path not in test_files:
                continue
            class_name, method_name = (requirement['name'].split('.', 1)
                                       if '.' in requirement['name']
                                       else (None, requirement['name']))
            for candidate_class, record in classes.items():
                if record['path'] != path:
                    continue
                if class_name is not None and candidate_class.rpartition('.')[2] != class_name:
                    continue
                definitions = _test_definitions(classes, candidate_class)
                if (definitions is not None and method_name in definitions
                        and (requirement['existing'] or definitions[method_name] in changed)):
                    matches.append(path)
                    break
        if matches:
            report['matching_definitions'].append(
                {'name': requirement['name'], 'files': matches})
        else:
            report['missing'].append(requirement)
    if report['missing']:
        report['state'] = 'refuse'
    return report
