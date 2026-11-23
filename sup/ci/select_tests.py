#!/usr/bin/env python3
"""Select related unittest modules from a trusted Git comparison."""
import argparse
import ast
from collections import deque
import fnmatch
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

TEST = re.compile(r'^sup/tests/test_[^/]+\.py$')


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True,
                          capture_output=True).stdout


def tokens(path):
    generic = {'', '.', 'sup', 'sup/tests'}
    return {item for item in (path, PurePosixPath(path).name,
            *(str(parent) for parent in PurePosixPath(path).parents)) if item not in generic}


def strings(node):
    return {n.value for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def json_strings(value):
    found, pending = set(), [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            found.add(item)
        elif isinstance(item, dict):
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return found


def roots_from_runner(root):
    tree = ast.parse((root/'sup/ci/run_unittests.py').read_text())
    roots = []
    inserts = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == 'IMPORT_ROOTS'
            for target in node.targets
        ):
            roots = ast.literal_eval(node.value)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == 'insert'
            and isinstance(node.func.value, ast.Attribute)
            and node.func.value.attr == 'path'
            and isinstance(node.func.value.value, ast.Name)
            and node.func.value.value.id == 'sys'
        ):
            inserts.append(ast.unparse(node))
    if roots != ['', 'sup', 'sup/tests']:
        raise ValueError('runner import roots are missing or unsupported')
    expected = [
        'sys.path.insert(0, str(ROOT))',
        "sys.path.insert(0, str(ROOT / 'sup'))",
        "sys.path.insert(0, str(ROOT / 'sup/tests'))",
    ]
    if inserts != expected:
        raise ValueError('runner import roots differ from actual sys.path inserts')
    return [root if not value else root/value for value in roots]


def graph(root, paths, overrides=None):
    overrides = overrides or {}
    restored = set(overrides)
    roots = roots_from_runner(root)
    parsed, refs, edges = {}, {}, {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f'unsafe Python path: {path}')
        source = overrides.get(path.resolve())
        tree = ast.parse(source if source is not None else path.read_text())
        parsed[path.resolve()] = tree
        refs[path.resolve()] = strings(tree)
    for path, tree in parsed.items():
        module = None
        for base in roots:
            try:
                rel = path.relative_to(base.resolve()).with_suffix('')
            except ValueError:
                continue
            if rel.name == '__init__':
                rel = rel.parent
            module = '.'.join(rel.parts)
            if module:
                break
        if module is None:
            continue
        package = module if path.name == '__init__.py' else module.rpartition('.')[0]
        targets = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ''
                if node.level:
                    if not package:
                        raise ValueError(f'invalid relative import in {path}')
                    name = importlib.util.resolve_name('.'*node.level + name, package)
                names = [name] if name else []
                for alias in node.names:
                    child = name+'.'+alias.name if name else alias.name
                    targets.update(module_import_paths_from_roots(roots, child, restored))
            else:
                continue
            for name in names:
                resolved = module_import_paths_from_roots(roots, name, restored)
                if not resolved and '.' in name:
                    fallback = name.rsplit('.', 1)[-1]
                    resolved = module_import_paths_from_roots(roots, fallback, restored)
                if resolved:
                    targets.update(resolved)
                elif any(module_path_from_roots(roots, prefix) for prefix in name.split('.')[:-1]):
                    raise ValueError(f'absent repository import target: {name}')
        edges[path] = targets
    return parsed, refs, edges


def module_path_from_roots(roots, name, restored=()):
    found = set()
    for base in roots:
        stem = base.joinpath(*name.split('.'))
        for candidate in (stem.with_suffix('.py'), stem/'__init__.py'):
            resolved = candidate.resolve()
            if candidate.is_file() or resolved in restored:
                found.add(resolved)
    if len(found) > 1:
        raise ValueError(f'ambiguous repository import: {name}')
    return next(iter(found), None)


def module_import_paths_from_roots(roots, name, restored=()):
    target = module_path_from_roots(roots, name, restored)
    if target is None:
        return set()
    paths = {target}
    parts = name.split('.')
    for base in roots:
        if target.is_relative_to(base.resolve()):
            relative = target.relative_to(base.resolve())
            # A module file has one path component per dotted name. Package
            # initializers execute for every ancestor component.
            package_parts = parts[:-1] if relative.name != '__init__.py' else parts
            for index in range(1, len(package_parts)+1):
                initializer = base.joinpath(*package_parts[:index], '__init__.py').resolve()
                if initializer.is_file() or initializer in restored:
                    paths.add(initializer)
            break
    return paths


def reverse_closure(seeds, reverse, string_edges, depth):
    distances = {item: 0 for item in seeds}
    pending = deque(sorted(distances))
    while pending:
        item = pending.popleft()
        distance = distances[item]
        if depth != 'transitive' and distance >= depth:
            continue
        for source in sorted(reverse.get(item, set()) | string_edges(item)):
            if source not in distances:
                distances[source] = distance + 1
                pending.append(source)
    return set(distances)


def changed_paths(root, base, head):
    raw = git(root, 'diff', '--name-status', '-z', '--no-renames', f'{base}...{head}')
    fields = raw.decode('utf-8', 'surrogateescape').split('\0')
    out, i = [], 0
    while i < len(fields)-1:
        status = fields[i]
        i += 1
        if status.startswith(('R', 'C')):
            raise ValueError('rename detection unexpectedly enabled')
        if not status:
            break
        out.append(fields[i])
        i += 1
    return out


def tree_files(root, head, suffix):
    names = git(root, 'ls-tree', '-r', '--name-only', '-z', head).split(b'\0')
    return [
        root / name.decode('utf-8', 'surrogateescape')
        for name in names
        if name and name.decode('utf-8', 'surrogateescape').endswith(suffix)
    ]


def select_paths(root, changed, config, parsed, refs, reverse, manifests, manifest_refs, overrides=None):
    overrides = overrides or {}
    tests = {p for p in parsed if p.is_file() and TEST.fullmatch(p.relative_to(root).as_posix())}
    selected, unmapped, risk, string_edge_cache = set(config['core']), [], [], {}
    for name in changed:
        norm = PurePosixPath(name).as_posix()
        if any(fnmatch.fnmatchcase(norm, pattern) for pattern in config['high_risk']):
            risk.append(norm)
        test_path = root/norm
        if TEST.fullmatch(norm) and test_path.is_file():
            selected.add(norm.removeprefix('sup/tests/'))
        related = set()
        if norm.endswith('.py'):
            target = test_path.resolve() if test_path.is_file() else None
            if target is None and (root / norm).resolve() in overrides:
                target = (root / norm).resolve()
            if target is not None:
                related.add(target.resolve())
                if target.exists() and TEST.fullmatch(norm):
                    selected.add(norm.removeprefix('sup/tests/'))
        tok = tokens(norm)
        related.update(path for path, literals in refs.items() if literals & tok)
        for manifest, strings_in_manifest in manifest_refs.items():
            if manifest.parent == (root/norm).parent or strings_in_manifest & tok:
                related.add(manifest)
                mpath = manifest.relative_to(root).as_posix()
                related.update(path for path, literals in refs.items()
                               if any(mpath in literal for literal in literals))
        reader_tree = next((prefix for prefix in (
            'sup/landing_parts/', 'sup/checks/', 'sup/prep/', 'sup/cmdlink/'
        ) if norm.startswith(prefix)), None)
        if norm.endswith('.py') and reader_tree:
            related.update(path for path, literals in refs.items()
                           if path.relative_to(root).as_posix().startswith('sup/checks/')
                           and any(reader_tree in literal for literal in literals))
        def string_edges(item):
            if item not in string_edge_cache:
                path = item.relative_to(root).as_posix() if item.is_relative_to(root) else ''
                string_edge_cache[item] = {source for source, literals in refs.items()
                                           if path and any(path in literal for literal in literals)}
            return string_edge_cache[item]
        closure = reverse_closure(related, reverse, string_edges, config['import_depth'])
        selected.update(p.relative_to(root/'sup/tests').as_posix() for p in closure & tests)
        unknown_type = not norm.endswith(('.py', '.json', '.sh', '.md'))
        source_or_data = norm.endswith(('.py', '.json', '.sh', '.md'))
        if (source_or_data and not (closure & tests)) or unknown_type or not test_path.exists():
            unmapped.append(norm)
    available = {p.relative_to(root/'sup/tests').as_posix() for p in tests}
    missing = selected - available - {'e2e/smoke.py'}
    if missing:
        raise ValueError('selected test modules missing: ' + ', '.join(sorted(missing)))
    return {'modules': sorted(selected), 'unmapped': sorted(set(unmapped)), 'high_risk': sorted(set(risk))}


def run(root, base, head, config_path):
    root = Path(root).resolve()
    if not re.fullmatch('[0-9a-f]{40}', base) or not re.fullmatch('[0-9a-f]{40}', head):
        raise ValueError('base and candidate must be full object ids')
    if git(root, 'rev-parse', '--verify', base+'^{commit}').decode().strip() != base:
        raise ValueError('trusted base commit is unavailable')
    actual = git(root, 'rev-parse', 'HEAD').decode().strip()
    if actual != head:
        raise ValueError('checked-out HEAD differs from expected candidate')
    config = json.loads(Path(config_path).read_text())
    if (not isinstance(config, dict) or set(config) != {'core', 'high_risk', 'import_depth'} or
            not isinstance(config['core'], list) or not config['core'] or
            len(config['core']) != len(set(config['core'])) or
            any(not isinstance(item, str) or not re.fullmatch(r'(?:test_[^/]+\.py|e2e/smoke\.py)', item)
                for item in config['core']) or
            not isinstance(config['high_risk'], list) or
            len(config['high_risk']) != len(set(config['high_risk'])) or
            any(not isinstance(item, str) or not item for item in config['high_risk'])):
        raise ValueError('invalid test-scope config')
    high_risk = config['high_risk']
    depth = config['import_depth']
    if depth != 'transitive' and (type(depth) is not int or depth < 1):
        raise ValueError('import_depth must be a positive integer or transitive')
    core = config['core']
    for item in core:
        path = root/'sup/tests'/item
        if (
            path.is_symlink()
            or not path.is_file()
            or not path.resolve().is_relative_to(root / 'sup/tests')
        ):
            raise ValueError(f'missing or unsafe core test: {item}')
    changed = changed_paths(root, base, head)
    python_paths = tree_files(root, head, '.py')
    json_paths = tree_files(root, head, '.json')
    overrides = {}
    json_overrides = {}
    for name in changed:
        if name.endswith('.py') and not (root/name).is_file():
            try:
                overrides[(root/name).resolve()] = git(root, 'show', f'{base}:{name}').decode()
            except subprocess.CalledProcessError:
                pass
            else:
                python_paths.append(root/name)
        if name.endswith('.json') and not (root/name).is_file():
            try:
                json_overrides[root/name] = json.loads(git(root, 'show', f'{base}:{name}'))
            except (subprocess.CalledProcessError, ValueError):
                pass
            else:
                json_paths.append(root/name)
    parsed, refs, edges = graph(root, python_paths, overrides)
    tests = {p for p in parsed if p.is_file() and TEST.fullmatch(p.relative_to(root).as_posix())}
    reverse = {}
    for source, targets in edges.items():
        for target in targets:
            reverse.setdefault(target, set()).add(source)
    manifests = {}
    for path in json_paths:
        if path in json_overrides:
            manifests[path.resolve()] = json_overrides[path]
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f'unsafe JSON manifest: {path}')
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        manifests[path.resolve()] = value
    manifest_refs = {path: json_strings(value) for path, value in manifests.items()}
    return select_paths(root, changed, config, parsed, refs, reverse, manifests, manifest_refs, overrides)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--head', required=True)
    parser.add_argument('--config', required=True)
    args = parser.parse_args()
    try:
        result = run(args.root, args.base, args.head, args.config)
    except Exception as error:
        print(json.dumps({'error': str(error), 'modules': []}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
