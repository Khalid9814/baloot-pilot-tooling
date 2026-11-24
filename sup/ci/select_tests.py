#!/usr/bin/env python3
"""Select related unittest modules from a trusted Git comparison."""
import argparse
import ast
from collections import deque
import fnmatch
from importlib.machinery import PathFinder
from importlib.util import resolve_name
import json
import modulefinder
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
    parsed = PurePosixPath(path)
    values = {path, parsed.name, *(str(parent) for parent in parsed.parents)}
    if parsed.suffix == '.py':
        values.update((parsed.stem, path[:-3].replace('/', '.')))
    return {item for item in values if item not in generic}

def strings(node):
    return {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}

def json_strings(value):
    found, pending = set(), [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            found.add(item)
        elif isinstance(item, (dict, list)):
            pending.extend(item.values() if isinstance(item, dict) else item)
    return found

def roots_from_runner(root):
    tree = ast.parse((root/'sup/ci/run_unittests.py').read_text())
    nodes = ast.walk(tree)
    declared_roots = next((ast.literal_eval(node.value) for node in nodes
                  if isinstance(node, ast.Assign) and any(
                      isinstance(target, ast.Name) and target.id == 'IMPORT_ROOTS'
                      for target in node.targets)), [])
    inserts = [ast.unparse(node) for node in ast.walk(tree)
               if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
               and node.func.attr == 'insert' and isinstance(node.func.value, ast.Attribute)
               and node.func.value.attr == 'path' and isinstance(node.func.value.value, ast.Name)
               and node.func.value.value.id == 'sys']
    root_insert = [
        'sys.path.insert(0, str(ROOT))',
        "sys.path.insert(0, str(ROOT / 'sup'))",
    ]
    test_insert = "sys.path.insert(0, str(ROOT / 'sup/tests'))"
    if inserts[:2] != root_insert or inserts[2:] not in ([], [test_insert]):
        raise ValueError('runner import roots differ from actual sys.path inserts')
    if declared_roots and declared_roots != ['', 'sup', 'sup/tests']:
        raise ValueError('runner import roots are missing or unsupported')
    if declared_roots and len(inserts) != len(declared_roots):
        raise ValueError('runner import roots differ from actual sys.path inserts')
    # sys.path.insert(0, ...) is applied in source order, so the last insert
    # has precedence at runtime.
    roots = [root, root/'sup']
    if len(inserts) == 3:
        roots.append(root/'sup/tests')
        return list(reversed(roots))
    return [root/'sup/tests', root/'sup', root]

def graph(root, paths, overrides=None):
    overrides = overrides or {}
    roots = roots_from_runner(root)
    parsed, refs, edges = {}, {}, {}
    for path in paths:
        if path.is_symlink() or not path.resolve().is_relative_to(root):
            raise ValueError(f'unsafe Python path: {path}')
        source = overrides.get(path.resolve())
        tree = ast.parse(source if source is not None else path.read_text())
        parsed[path.resolve()] = tree
        refs[path.resolve()] = strings(tree)
        edges[path.resolve()] = set()
    module_index = {}
    for source in parsed:
        for base in roots:
            if source.is_relative_to(base):
                relative = source.relative_to(base).with_suffix('')
                if relative.name == '__init__':
                    relative = relative.parent
                module_index.setdefault('.'.join(relative.parts), source)

    def resolve_module(name):
        parts = name.split('.')
        for base in roots:
            search = [str(base)]
            spec = None
            for part in parts:
                spec = PathFinder.find_spec(part, search)
                if spec is None:
                    break
                if spec.submodule_search_locations is not None:
                    search = list(spec.submodule_search_locations)
            if spec is not None and spec.origin and spec.origin.endswith('.py'):
                target = Path(spec.origin).resolve()
                if target in parsed or target.is_file():
                    break
        else:
            target = module_index.get(name)
            if target is None:
                return set()
            base = next(item for item in roots if target.is_relative_to(item))
        found = {target}
        package_parts = parts if target.name == '__init__.py' else parts[:-1]
        for index in range(1, len(package_parts)+1):
            init = (base.joinpath(*package_parts[:index])/'__init__.py').resolve()
            if init in parsed:
                found.add(init)
        return found

    def has_repository_prefix(name):
        parts = name.split('.')
        return any(
            resolve_module('.'.join(parts[:end]))
            for end in range(1, len(parts))
        )

    class DirectModuleFinder(modulefinder.ModuleFinder):
        def import_module(self, partname, fqname, parent):
            search = parent.__path__ if parent else self.path
            spec = PathFinder.find_spec(partname, search)
            if spec is not None and spec.loader is None:
                found = self.modules.get(fqname)
                if found is None:
                    found = self.add_module(fqname)
                    found.__path__ = list(spec.submodule_search_locations or ())
                if parent:
                    setattr(parent, partname, found)
                return found
            return super().import_module(partname, fqname, parent)

        def import_hook(self, name, caller=None, fromlist=None, level=-1):
            if fromlist:
                self.attributes.update(name+'.'+item for item in fromlist if item != '*')
            elif name not in self.attributes:
                if has_repository_prefix(name) and not resolve_module(name):
                    raise ValueError(f'absent repository import target: {name}')
            if caller is not None and caller.__file__:
                source = Path(caller.__file__).resolve()
                if source in edges:
                    names = [name]
                    if fromlist:
                        names.extend(name+'.'+item for item in fromlist if item != '*')
                    for item in names:
                        edges[source].update(resolve_module(item))
                    return None
            return super().import_hook(name, caller, fromlist, level)

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.attributes = set()

    finder = DirectModuleFinder(path=[str(base) for base in roots])
    for source in parsed:
        if not source.is_file():
            continue
        relative = next((source.relative_to(base).with_suffix('') for base in roots
                         if source.is_relative_to(base)), None)
        if relative is None:
            continue
        if relative.name == '__init__':
            relative = relative.parent
        name = '.'.join(relative.parts)
        finder.import_hook(name)
    for name in finder.badmodules:
        if name in finder.attributes:
            continue
        if has_repository_prefix(name) and not resolve_module(name):
            raise ValueError(f'absent repository import target: {name}')
    # Detailed runtime-loader edges are added in slice 2; conservatively mark
    # the partial graph so the oracle checks coverage fail-closed.
    return parsed, refs, edges, True, set()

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
    return [root/name.decode('utf-8', 'surrogateescape') for name in names
            if name and name.decode('utf-8', 'surrogateescape').endswith(suffix)]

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
                path_tokens = tokens(path) if path else set()
                string_edge_cache[item] = {
                    source for source, literals in refs.items()
                    if path_tokens and any(token in literal for token in path_tokens
                                           for literal in literals)
                }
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
    parsed, refs, edges, _unresolved, _runtime_targets = graph(root, python_paths, overrides)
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
    for name in ('root', 'base', 'head', 'config'):
        parser.add_argument('--'+name, required=True)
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
