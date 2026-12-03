"""Required library admission and frozen-tree import publication gate."""
# LIBRARY_ADMISSION: AST | Python 3.12 stdlib ast |
#   ast.parse, AST node classes/fields, ast.walk, ast.iter_child_nodes |
#   Python 3.12 Library Reference, ast, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: Git | Python 3.12 stdlib subprocess | subprocess.run(argv) |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: plan JSON | Python 3.12 stdlib json | json.loads |
#   Python 3.12 Library Reference, json, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: module spec | Python 3.12 stdlib importlib.util | spec_from_file_location |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: module load | Python 3.12 stdlib importlib.util | module_from_spec |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: environment | Python 3.12 stdlib os | environ.get |
#   Python 3.12 Library Reference, os, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: interpreter | Python 3.12 stdlib sys | version_info, stdlib_module_names |
#   Python 3.12 Library Reference, sys, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: paths | Python 3.12 stdlib pathlib | Path, PurePosixPath.parent.parts |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: path reads | Python 3.12 stdlib pathlib | Path.read_text, read_bytes, with_name |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: grammar | Python 3.12 stdlib re | re.fullmatch |
#   Python 3.12 Library Reference, re, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: issue parser | markdown-it-py 3.0.0 | MarkdownIt, parse |
#   markdown-it-py 3.0.0 API documentation, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: tables | markdown-it-py 3.0.0 | enable('table') |
#   markdown-it-py 3.0.0 API documentation, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: headings | repo tooling_admission.py | _admission_headings |
#   source receipt origin/main 5b051c58, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: providers | repo tooling_admission.py | admitted_libraries |
#   source receipt origin/main 5b051c58, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: aliases | repo tooling_admission.py | ADMITTED_IMPORT_ALIASES |
#   source receipt origin/main 5b051c58, checked 2026-11-26 |
#   sup/engine/library_gate.py |
# LIBRARY_ADMISSION: safe text | repo:sup/engine/tooling_admission.py#normalize_admission_row |
#     normalize_admission_row | source receipt origin/main 52948037, checked 2026-11-27 |
#     sup/engine/library_gate.py
# LIBRARY_ADMISSION: row normalization | repo tooling_admission.py | normalize_admission_row, split_admission_fields |
#   source receipt current candidate, checked 2026-11-26 |
#   sup/engine/library_gate.py |
import ast
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath


def _admission():
    path = Path(__file__).with_name('tooling_admission.py')
    spec = importlib.util.spec_from_file_location('tooling_admission_gate', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def is_repo_provider(provider):
    match = re.fullmatch(r'repo:(.+\.py)#([A-Za-z_][A-Za-z0-9_]*)', provider)
    if not match:
        return False
    path = match.group(1)
    parts = PurePosixPath(path).parts
    components = path.split('/')
    return (not PurePosixPath(path).is_absolute()
            and all(part not in ('', '.', '..') for part in components)
            and all(part not in ('', '.', '..') for part in parts)
            and bool(parts))


def _required_section(body):
    admission = _admission()
    parser = admission.MarkdownIt('commonmark').enable('table')
    tokens = parser.parse(body)
    headings = admission._admission_headings(tokens, 'Required libraries')
    if len(headings) != 1:
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    start = headings[0] + 3
    while start < len(tokens) and tokens[start].type == 'blank_line':
        start += 1
    if start >= len(tokens):
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    section_end = next((index for index in range(start, len(tokens))
                        if tokens[index].type == 'heading_open'
                        and tokens[index].tag == 'h2'), len(tokens))
    section_tokens = tokens[start:section_end]
    if tokens[start].type == 'paragraph_open':
        inline = tokens[start + 1]
        text = inline.content
        if text != 'None: the change only wires existing in-repo helpers':
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        if start + 3 >= len(tokens) or tokens[start + 3].type != 'paragraph_open':
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        helpers = tokens[start + 4].content
        if not re.fullmatch(
                r'Existing helpers: repo:[A-Za-z0-9_./-]+\.py#[A-Za-z_][A-Za-z0-9_]*'
                r'(, repo:[A-Za-z0-9_./-]+\.py#[A-Za-z_][A-Za-z0-9_]*)*', helpers):
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        refs = helpers[len('Existing helpers: '):].split(', ')
        if not all(is_repo_provider(ref) for ref in refs):
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        if any(token.type == 'table_open' for token in section_tokens):
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        return {'none': True, 'helpers': refs, 'rows': []}
    if tokens[start].type != 'table_open':
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    rows = []
    tables = 0
    current = None
    for token in section_tokens:
        if token.type == 'table_open':
            tables += 1
        elif token.type == 'tr_open':
            current = []
        elif token.type == 'inline' and current is not None:
            value = token.content.replace('`', "'").replace('|', '\\|')
            value = admission.normalize_admission_row(value)
            current.append(value)
        elif token.type == 'tr_close' and current is not None:
            rows.append(current)
            current = None
    expected = ['need', 'library@version', 'exact API the writer must call', 'calling file']
    if tables != 1 or not rows or rows[0] != expected:
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    data = rows[1:]
    if not data or any(len(row) != 4 or not all(row) for row in data):
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    if len({tuple(row) for row in data}) != len(data):
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    libraries = _admission().admitted_libraries()
    for row in data:
        if row[1] == 'exception':
            call_file, prefix, test_text = row[3].partition('; edge-case tests: ')
            edge_tests, bypass_prefix, bypass_tests = test_text.partition('; bypass tests: ')
            if (not row[0].startswith('exception: ') or not row[0][11:]
                    or '; spec: ' not in row[2] or not row[2].split('; spec: ', 1)[1]
                    or not call_file or not prefix or not edge_tests
                    or not bypass_prefix or not bypass_tests):
                raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
            continue
        provider = row[1]
        if provider.endswith(' (stdlib)'):
            module = provider[:-9]
            if (not _dotted_identifier(module)
                    or module.split('.')[0] not in sys.stdlib_module_names):
                raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        elif '@' in provider:
            distribution, sep, version = provider.partition('@')
            if not sep or libraries.get(distribution) != version:
                raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
        elif not is_repo_provider(provider):
            raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    return {'none': False, 'rows': data}


def _dotted_identifier(value):
    parts = value.split('.')
    return bool(parts) and all(part.isidentifier() for part in parts)


def validate_issue(path):
    if os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES') != '1':
        return 0
    _required_section(Path(path).read_text(encoding='utf-8'))
    return 0


def bind_plan(issue_path, plan_path):
    if os.environ.get('PILOT_REQUIRE_REQUIRED_LIBRARIES') != '1':
        return 0
    issue_body = Path(issue_path).read_text(encoding='utf-8')
    section = _required_section(issue_body)
    writer = writer_receipts(issue_body)
    plan = json.loads(Path(plan_path).read_text(encoding='utf-8'))
    rows = plan.get('library_admission') if isinstance(plan, dict) else None
    if section['none']:
        if (rows != ['none | no generic logic is added']
                or (writer is not None and writer)):
            raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
        return 0
    if not isinstance(rows, list):
        raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
    repair = os.environ.get('PILOT_REPAIR_PLAN') == '1'
    used = set()
    for raw in rows:
        clean = _admission().normalize_admission_row(raw)
        if len(clean) > 300:
            raise ValueError('DEPENDENCY_REQUEST: normalized library admission row exceeds 300 characters')
        fields = _admission().split_admission_fields(clean)
        if fields[0] == 'exception' and len(fields) == 5:
            need = next((r for r in section['rows'] if r[0] == 'exception: ' + fields[1]), None)
            if not need:
                raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
            if fields != _exception_plan_fields(need):
                raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
            used.add(tuple(need))
            continue
        if len(fields) != 5 or not all(fields):
            raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
        provider = fields[1]
        matched = None
        for row in section['rows']:
            if (tuple(row) not in used and fields[0] == row[0]
                    and provider == _plan_provider(row[1])
                    and fields[2] == row[2] and fields[4] == row[3]):
                matched = row
                break
        if not matched or not fields[3]:
            raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
        key = (fields[0], provider, fields[2], fields[4])
        if writer is not None and not repair and writer.get(key) != fields[3]:
            raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
        used.add(tuple(matched))
    if len(used) != len(section['rows']) or len(rows) != len(used):
        raise ValueError('DEPENDENCY_REQUEST: library admission does not match Required libraries')
    return 0


def _exception_plan_fields(need):
    call_file, edge_prefix, test_text = need[3].partition('; edge-case tests: ')
    edge_tests, bypass_prefix, bypass_tests = test_text.partition('; bypass tests: ')
    if not call_file or not edge_prefix or not edge_tests or not bypass_prefix or not bypass_tests:
        raise ValueError('DEPENDENCY_REQUEST: malformed Required libraries')
    expected_tests = f'edge-case tests:{edge_tests}; bypass tests:{bypass_tests}'
    return ['exception', need[0][len('exception: '):],
            need[2].split('; spec: ', 1)[0],
            need[2].split('; spec: ', 1)[1] if '; spec: ' in need[2] else '',
            expected_tests]


def _plan_provider(provider):
    return provider[:-9] if provider.endswith(' (stdlib)') else provider


def _clean_receipt(receipt):
    admission = _admission()
    if (not isinstance(receipt, str) or '\n' in receipt or '\r' in receipt
            or '`' in receipt or admission._has_control_characters(receipt)):
        raise ValueError('DEPENDENCY_REQUEST: malformed library admission receipt')
    clean = admission.normalize_admission_row(receipt)
    if (not clean or len(clean) > 80 or '`' in clean
            or len(admission.split_admission_fields(clean)) != 1
            or not re.fullmatch(r'.+, checked [0-9]{4}-[0-9]{2}-[0-9]{2}', clean)):
        raise ValueError('DEPENDENCY_REQUEST: malformed library admission receipt')
    return clean


def writer_receipts(issue_body):
    admission = _admission()
    tokens = admission.MarkdownIt('commonmark').parse(issue_body)
    headings = admission._admission_headings(tokens)
    if not headings:
        return None
    malformed = 'DEPENDENCY_REQUEST: malformed writer library admission'
    if len(headings) != 1:
        raise ValueError(malformed)
    start = headings[0] + 3
    while start < len(tokens) and tokens[start].type == 'blank_line':
        start += 1
    if start >= len(tokens):
        raise ValueError(malformed)
    token = tokens[start]
    if token.type == 'fence' and token.info.strip() == 'text':
        lines = token.content.rstrip('\n').split('\n')
    elif token.type == 'paragraph_open' and start + 1 < len(tokens):
        lines = tokens[start + 1].content.splitlines()
    else:
        raise ValueError(malformed)
    result = {}
    none_row = False
    seen_row = False
    for line in lines:
        if not line.strip():
            continue
        if '`' in line:
            raise ValueError('DEPENDENCY_REQUEST: malformed library admission receipt')
        fields = admission.split_admission_fields(
            admission.normalize_admission_row(line))
        if fields == ['none', 'no generic logic is added']:
            if seen_row:
                raise ValueError(malformed)
            none_row = True
            seen_row = True
            continue
        if fields and fields[0] == 'none':
            raise ValueError(malformed)
        if none_row:
            raise ValueError(malformed)
        seen_row = True
        if len(fields) != 5 or not all(fields):
            raise ValueError(malformed)
        if fields[0] in ('exception', 'none'):
            continue
        key = (fields[0], fields[1], fields[2], fields[4])
        if key in result:
            raise ValueError(malformed)
        result[key] = fields[3]
    return result


def derive_plan_rows(issue_body, receipts):
    section = _required_section(issue_body)
    ordinary = [row for row in section['rows'] if row[1] != 'exception']
    preflight = os.environ.get('PILOT_SPEC_PREFLIGHT') == '1'
    writer = None if preflight else writer_receipts(issue_body)
    if writer is None and (not isinstance(receipts, list) or len(receipts) != len(ordinary)):
        raise ValueError('DEPENDENCY_REQUEST: library admission receipt count mismatch')
    if section['none']:
        return ['none | no generic logic is added']
    admission = _admission()
    rows = []
    receipt_index = 0
    for need in section['rows']:
        if need[1] == 'exception':
            rows.append(' | '.join(_exception_plan_fields(need)))
            continue
        if writer is None:
            receipt = receipts[receipt_index]
            receipt_index += 1
        else:
            key = (need[0], _plan_provider(need[1]), need[2], need[3])
            if key not in writer:
                raise ValueError(
                    'DEPENDENCY_REQUEST: writer library admission does not match Required libraries')
            receipt = writer.pop(key)
        clean = _clean_receipt(receipt)
        repo = re.fullmatch(r'repo:(.+\.py)#([A-Za-z_][A-Za-z0-9_]*)', need[1])
        if (writer is not None and repo and not clean.startswith(
                PurePosixPath(repo.group(1)).name + '#' + repo.group(2) + ', checked ')):
            raise ValueError(
                'DEPENDENCY_REQUEST: writer library receipt does not name the repo provider')
        fields = [need[0], _plan_provider(need[1]), need[2], clean, need[3]]
        rows.append(' | '.join(fields))
    if writer:
        raise ValueError(
            'DEPENDENCY_REQUEST: writer library admission does not match Required libraries')
    return admission.validate_admission(rows)


GIT_PREFIX = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'core.fsmonitor=false',
              '-c', 'core.untrackedCache=false', '-c', 'commit.gpgsign=false']


def _git(root, *args):
    env = dict(os.environ)
    env['GIT_NO_REPLACE_OBJECTS'] = '1'
    result = subprocess.run(GIT_PREFIX + list(args), cwd=root, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise ValueError('DEPENDENCY_REQUEST: frozen import gate Git error')
    return result.stdout


def _tree_paths(root, tree):
    raw = _git(root, 'ls-tree', '-r', '--name-only', '-z', tree)
    return {item.decode('utf-8') for item in raw.split(b'\0') if item}


def _imports(source, path):
    tree = ast.parse(source, filename=path)
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend((alias.name, ()) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = '.' * node.level + (node.module or '')
            members = tuple(alias.name for alias in node.names if alias.name != '*')
            names.append((module, members))
    return names


def _module_locations(source_path, name):
    dotted = name.replace('.', '/')
    directories = [str(PurePosixPath(source_path).parent), '.', 'sup', 'sup/engine']
    for directory in dict.fromkeys(directories):
        prefix = '' if directory == '.' else directory + '/'
        yield prefix + dotted


def _module_path(root, source_path, name, checked):
    for location in _module_locations(source_path, name):
        if (location + '.py' in checked or location + '/__init__.py' in checked
                or any(path.startswith(location + '/') for path in checked)):
            return True
    return False


def _namespace_package(source_path, name, checked):
    for location in _module_locations(source_path, name):
        if (location + '/__init__.py' not in checked
                and any(path.startswith(location + '/') for path in checked)):
            return True
    return False


def _relative_location(source_path, level, module):
    package = list(PurePosixPath(source_path).parent.parts)
    if level > len(package) + 1:
        return None
    if level > 1:
        package = package[:-(level - 1)]
    if module:
        package.extend(module.split('.'))
    return '/'.join(package)


def _location_exists(location, checked):
    if not location:
        return True
    return (location + '.py' in checked or location + '/__init__.py' in checked
            or any(path.startswith(location + '/') for path in checked))


def _module_bindings(root, tree, location, checked):
    candidates = ([location + '.py', location + '/__init__.py']
                  if location else ['__init__.py'])
    path = next((candidate for candidate in candidates if candidate in checked), None)
    if path is None:
        return set()
    source = _git(root, 'show', f'{tree}:{path}').decode('utf-8')
    module = ast.parse(source, filename=path)
    bindings = set()
    pending = list(module.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bindings.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                bindings.update(_target_bindings(target))
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            bindings.update(_target_bindings(node.target))
            pending.extend(node.body + node.orelse)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars:
                    bindings.update(_target_bindings(item.optional_vars))
            pending.extend(node.body)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bindings.update(alias.asname or alias.name.split('.')[0] for alias in node.names)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                bindings.add(node.name)
            pending.extend(node.body)
        elif isinstance(node, (ast.If, ast.While, ast.Try, ast.TryStar, ast.Match)):
            pending.extend(ast.iter_child_nodes(node))
    return bindings


def _target_bindings(target):
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_target_bindings(item) for item in target.elts))
    if isinstance(target, ast.Starred):
        return _target_bindings(target.value)
    return set()


def _relative_import_resolves(root, source_path, tree, checked, module, level, members):
    location = _relative_location(source_path, level, module)
    if location is None or not _location_exists(location, checked):
        return False
    if not members:
        return True
    bindings = _module_bindings(root, tree, location, checked)
    for member in members:
        child = f'{location}/{member}' if location else member
        if member not in bindings and not _location_exists(child, checked):
            return False
    return True


def check_imports(root, base, checked_tree, changed_file):
    paths = [item.decode('utf-8') for item in Path(changed_file).read_bytes().split(b'\0') if item]
    py_paths = [path for path in paths if path.endswith('.py')]
    if not py_paths:
        return 0
    if sys.version_info[:2] != (3, 12):
        raise ValueError('DEPENDENCY_REQUEST: import gate requires Python 3.12')
    checked = _tree_paths(root, checked_tree)
    base_paths = _tree_paths(root, base)
    admission = _admission()
    libraries = admission.admitted_libraries()
    aliases = dict(admission.ADMITTED_IMPORT_ALIASES)
    admitted = set(sys.stdlib_module_names)
    admitted.update(distribution.replace('-', '_') for distribution in libraries)
    admitted.update(aliases.values())
    for path in py_paths:
        if path not in checked:
            continue
        candidate = _git(root, 'show', f'{checked_tree}:{path}')
        try:
            new_imports = _imports(candidate.decode('utf-8'), path)
            old_imports = []
            if path in base_paths:
                original = _git(root, 'show', f'{base}:{path}').decode('utf-8')
                old_imports = _imports(original, path)
        except (UnicodeDecodeError, SyntaxError, ValueError) as error:
            raise ValueError('DEPENDENCY_REQUEST: import gate source parse failed') from error
        remaining = list(old_imports)
        added = []
        for name in new_imports:
            if name in remaining:
                remaining.remove(name)
            else:
                added.append(name)
        for name, members in added:
            if name.startswith('.'):
                level = len(name) - len(name.lstrip('.'))
                module = name[level:]
                if not _relative_import_resolves(
                        root, path, checked_tree, checked, module, level, members):
                    raise ValueError(f'DEPENDENCY_REQUEST: unresolved relative import {name} in {path}')
                continue
            top = name.split('.', 1)[0]
            first_party = _module_path(root, path, name, checked)
            if top not in admitted and not first_party:
                raise ValueError(f'DEPENDENCY_REQUEST: unapproved import {name} in {path}')
            if top not in admitted and first_party and _namespace_package(path, name, checked):
                for member in members:
                    child = f'{name}.{member}'
                    if not _module_path(root, path, child, checked):
                        raise ValueError(
                            f'DEPENDENCY_REQUEST: unapproved import {child} in {path}')
    return 0


def action(argv):
    mode = argv[0]
    if mode == 'issue':
        return validate_issue(argv[1])
    if mode == 'plan':
        return bind_plan(argv[1], argv[2])
    if mode == 'imports':
        return check_imports(argv[1], argv[2], argv[3], argv[4])
    if mode == 'repo-provider':
        return int(is_repo_provider(argv[1]))
    raise ValueError('unknown library gate action')
