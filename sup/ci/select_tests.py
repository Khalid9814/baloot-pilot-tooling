#!/usr/bin/env python3
"""Select related unittest modules from a trusted Git comparison."""
import argparse
import ast
import fnmatch
import importlib.util
import json
import jsonschema
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

HIGH = ('AGENTS.md', 'CLAUDE.md', '.codex/**', '.github/**', 'sup/checks/**',
        'sup/prep/**', 'sup/landing_parts/**', 'sup/cmdlink/**',
        '**/*extraction*.json', '*extraction*.json', '**/*behavior-revisions*.json',
        '*behavior-revisions*.json', 'runtime-entry-inventory*',
        'sup/ci/select_tests.py', 'sup/ci/test-scope.json')
TEST = re.compile(r'^sup/tests/test_[^/]+\.py$')


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True,
                          capture_output=True).stdout


def tokens(path):
    return {path, PurePosixPath(path).name, *(str(parent) for parent in PurePosixPath(path).parents if str(parent) != '.')}


def strings(node):
    return {n.value for n in ast.walk(node)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def json_strings(value):
    found, pending = set(), [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str): found.add(item)
        elif isinstance(item, dict): pending.extend(item.values())
        elif isinstance(item, list): pending.extend(item)
    return found


def roots_from_runner(root):
    tree = ast.parse((root/'sup/ci/run_unittests.py').read_text())
    roots = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'IMPORT_ROOTS' for t in node.targets):
            roots = ast.literal_eval(node.value)
    if roots != ['', 'sup', 'sup/tests']:
        raise ValueError('runner import roots are missing or unsupported')
    return [root if not value else root/value for value in roots]


def graph(root, paths, overrides=None):
    overrides = overrides or {}
    roots = roots_from_runner(root)
    parsed, refs, edges = {}, {}, {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root): raise ValueError(f'unsafe Python path: {path}')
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
            if rel.name == '__init__': rel = rel.parent
            module = '.'.join(rel.parts)
            if module: break
        if module is None: continue
        package = module if path.name == '__init__.py' else module.rpartition('.')[0]
        targets = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                name = node.module or ''
                if node.level:
                    if not package: raise ValueError(f'invalid relative import in {path}')
                    name = importlib.util.resolve_name('.'*node.level + name, package)
                names = [name] if name else []
                for alias in node.names:
                    child = name+'.'+alias.name if name else alias.name
                    if child_path := module_path_from_roots(roots, child): targets.add(child_path)
            else: continue
            for name in names:
                target = module_path_from_roots(roots, name)
                if target is None and '.' in name:
                    target = module_path_from_roots(roots, name.rsplit('.', 1)[-1])
                if target is not None: targets.add(target)
                elif any(module_path_from_roots(roots, prefix) for prefix in name.split('.')[:-1]):
                    raise ValueError(f'absent repository import target: {name}')
        edges[path] = targets
    return parsed, refs, edges


def module_path_from_roots(roots, name):
    found = set()
    for base in roots:
        stem = base.joinpath(*name.split('.'))
        for candidate in (stem.with_suffix('.py'), stem/'__init__.py'):
            if candidate.is_file(): found.add(candidate.resolve())
    if len(found) > 1: raise ValueError(f'ambiguous repository import: {name}')
    return next(iter(found), None)


def changed_paths(root, base, head):
    raw = git(root, 'diff', '--name-status', '-z', '--no-renames', f'{base}...{head}')
    fields = raw.decode('utf-8', 'surrogateescape').split('\0')
    out, i = [], 0
    while i < len(fields)-1:
        status = fields[i]; i += 1
        if status.startswith(('R', 'C')): raise ValueError('rename detection unexpectedly enabled')
        if not status: break
        out.append(fields[i]); i += 1
    return out


def tree_files(root, head, suffix):
    return [root/name.decode('utf-8', 'surrogateescape') for name in git(root, 'ls-tree', '-r', '--name-only', '-z', head).split(b'\0')
            if name and name.decode('utf-8', 'surrogateescape').endswith(suffix)]


def run(root, base, head, config_path):
    root = Path(root).resolve()
    if not re.fullmatch('[0-9a-f]{40}', base) or not re.fullmatch('[0-9a-f]{40}', head):
        raise ValueError('base and candidate must be full object ids')
    if git(root, 'rev-parse', '--verify', base+'^{commit}').decode().strip() != base:
        raise ValueError('trusted base commit is unavailable')
    actual = git(root, 'rev-parse', 'HEAD').decode().strip()
    if actual != head: raise ValueError('checked-out HEAD differs from expected candidate')
    config = json.loads(Path(config_path).read_text())
    jsonschema.validate(config, {'type': 'object', 'required': ['core'], 'additionalProperties': False,
        'properties': {'core': {'type': 'array', 'minItems': 1, 'uniqueItems': True,
            'items': {'type': 'string', 'pattern': r'^(?:test_[^/]+\.py|e2e/smoke\.py)$'}}}})
    core = config['core']
    for item in core:
        path = root/'sup/tests'/item
        if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root/'sup/tests'): raise ValueError(f'missing or unsafe core test: {item}')
    changed = changed_paths(root, base, head)
    python_paths = tree_files(root, head, '.py')
    overrides = {}
    for name in changed:
        if name.endswith('.py') and not (root/name).is_file():
            try: overrides[(root/name).resolve()] = git(root, 'show', f'{base}:{name}').decode()
            except subprocess.CalledProcessError: pass
            else: python_paths.append(root/name)
    parsed, refs, edges = graph(root, python_paths, overrides)
    tests = {p for p in parsed if p.is_file() and TEST.fullmatch(p.relative_to(root).as_posix())}
    reverse = {}
    for source, targets in edges.items():
        for target in targets: reverse.setdefault(target, set()).add(source)
    manifests = {}
    for path in tree_files(root, head, '.json'):
        if path.is_symlink() or not path.resolve().is_relative_to(root): raise ValueError(f'unsafe JSON manifest: {path}')
        try: value = json.loads(path.read_text())
        except (OSError, ValueError): continue
        manifests[path.resolve()] = value
    selected, unmapped, risk = set(core), [], []
    for name in changed:
        norm = PurePosixPath(name).as_posix()
        if any(fnmatch.fnmatchcase(norm, pattern) for pattern in HIGH): risk.append(norm)
        test_path = root/norm
        if TEST.fullmatch(norm) and test_path.is_file(): selected.add(norm.removeprefix('sup/tests/'))
        related = set()
        if norm.endswith('.py'):
            target = test_path.resolve() if test_path.is_file() else None
            if target is None and (root/norm).resolve() in overrides:
                target = (root/norm).resolve()
            if target is not None:
                related.add(target.resolve())
                if target.exists() and target.name.startswith('test_'): selected.add(target.name)
        tok = tokens(norm)
        for path, literals in refs.items():
            if literals & tok: related.add(path)
        for manifest, value in manifests.items():
            if manifest.is_relative_to((root/norm).parent) or json_strings(value) & tok:
                related.add(manifest)
                mpath = manifest.relative_to(root).as_posix()
                for path, literals in refs.items():
                    if any(mpath in literal for literal in literals): related.add(path)
        if norm.endswith('.py') and (norm.startswith(('sup/landing_parts/', 'sup/checks/', 'sup/prep/', 'sup/cmdlink/'))):
            check_readers = {p for p, literals in refs.items()
                             if p.relative_to(root).as_posix().startswith('sup/checks/')
                             and (literals & tok or any(norm in literal for literal in literals))}
            related.update(check_readers)
        closure, todo = set(), list(related)
        while todo:
            item = todo.pop()
            if item in closure: continue
            closure.add(item); todo.extend(reverse.get(item, ()))
        selected.update(p.relative_to(root/'sup/tests').as_posix() for p in closure & tests)
        if (norm.endswith('.py') and not related) or not norm.endswith(('.py', '.json', '.sh', '.md')) or not test_path.exists(): unmapped.append(norm)
    available = {p.relative_to(root/'sup/tests').as_posix() for p in tests}
    missing = selected - available - {'e2e/smoke.py'}
    if missing: raise ValueError('selected test modules missing: '+', '.join(sorted(missing)))
    return {'modules': sorted(selected), 'unmapped': sorted(set(unmapped)), 'high_risk': sorted(set(risk))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', required=True); parser.add_argument('--base', required=True)
    parser.add_argument('--head', required=True); parser.add_argument('--config', required=True)
    args = parser.parse_args()
    try: result = run(args.root, args.base, args.head, args.config)
    except Exception as error:
        print(json.dumps({'error': str(error), 'modules': []}), file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__': raise SystemExit(main())
