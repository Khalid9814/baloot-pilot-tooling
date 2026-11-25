#!/usr/bin/env python3
"""Select unittest modules related to a trusted base-to-head diff."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys

# LIBRARY_ADMISSION: import census | importlib@Python 3.12, sys@Python 3.12 | sys.modules, module __spec__/__file__ |
#   Python 3.12 importlib and sys documentation (2026-11-24) | sup/ci/select_tests.py
# LIBRARY_ADMISSION: parallel workers | concurrent.futures@Python 3.12, subprocess@Python 3.12 |
#   ThreadPoolExecutor, subprocess.run |
#   Python 3.12 concurrent.futures and subprocess documentation (2026-11-24) | sup/ci/select_tests.py
# LIBRARY_ADMISSION: literal reference scan | git@2.43 | git grep -F |
#   git grep documentation (2026-11-24) | sup/ci/select_tests.py
# LIBRARY_ADMISSION: argument parsing | argparse@Python 3.12 | ArgumentParser, parse_args |
#   Python 3.12 argparse documentation (2026-11-24) | sup/ci/select_tests.py
# LIBRARY_ADMISSION: output | json@Python 3.12 | json.loads, json.dumps |
#   Python 3.12 json documentation (2026-11-24) | sup/ci/select_tests.py


ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / 'sup/tests'


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout


def git_paths(root, *args):
    return [value.decode() for value in git(root, *args).split(b'\0') if value]


def test_files(root):
    return sorted(path for path in (root / 'sup/tests').glob('test_*.py'))


def module_name(path):
    return path.stem


def census(root, paths):
    """Import each test once across isolated workers and record loaded origins."""
    worker = r'''
import importlib, json, os, sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
sys.path[:] = [str(root/'sup/tests'), str(root/'sup'), str(root)] + [
    path for path in sys.path
    if path and not Path(path).resolve().is_relative_to(root)
]
names = json.load(sys.stdin)
result = {}
def repository_files():
    files = set()
    for module in tuple(sys.modules.values()):
        spec = getattr(module, '__spec__', None)
        for value in (getattr(module, '__file__', None), getattr(spec, 'origin', None)):
            if value and value not in ('built-in', 'frozen'):
                absolute = os.path.abspath(value)
                if absolute.startswith(str(root) + os.sep) and absolute.endswith('.py'):
                    files.add(os.path.relpath(absolute, root).replace(os.sep, '/'))
    return files
for name in names:
    for key, module in tuple(sys.modules.items()):
        spec = getattr(module, '__spec__', None)
        values = (getattr(module, '__file__', None), getattr(spec, 'origin', None))
        if any(value and value not in ('built-in', 'frozen')
               and os.path.abspath(value).startswith(str(root) + os.sep)
               and os.path.abspath(value).endswith('.py') for value in values):
            sys.modules.pop(key, None)
    importlib.import_module(name)
    result[name] = sorted(repository_files())
print(json.dumps(result))
'''
    chunks = [paths[index::8] for index in range(8) if paths[index::8]]

    def run(chunk):
        names = [module_name(path) for path in chunk]
        completed = subprocess.run(
            [sys.executable, '-I', '-B', '-c', worker, str(root)],
            input=json.dumps(names).encode(), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=120,
        )
        if completed.returncode:
            raise RuntimeError(completed.stderr.decode(errors='replace').strip())
        result = json.loads(completed.stdout)
        if set(result) != set(names):
            raise ValueError('import census did not report every test module')
        return result

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(run, chunks))
    census_result = {}
    for batch in results:
        census_result.update(batch)
    return census_result


def git_grep(root, patterns, candidates):
    if not candidates:
        return set()
    command = ['git', '-C', str(root), 'grep', '-l', '-F', '-z']
    for pattern in patterns:
        command.extend(['-e', pattern])
    command.extend(['--', *sorted(candidates)])
    completed = subprocess.run(command, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE)
    if completed.returncode not in (0, 1):
        raise RuntimeError(completed.stderr.decode(errors='replace').strip())
    return {path.decode() for path in completed.stdout.split(b'\0') if path}


def must_run_all(path):
    if path.startswith(('sup/ci/', '.github/')):
        return True
    if path.startswith('sup/tests/') and not (
            path.startswith('sup/tests/test_') and path.endswith('.py')):
        return True
    name = Path(path).name.lower()
    return name.endswith('.json') and any(
        word in name for word in ('closure', 'extraction', 'seal', 'manifest'))


def is_documentation(path):
    return path.endswith('.md') and (
        path.startswith('docs/') or '/' not in path)


def select_paths(root, changed):
    """Select modules for an already computed list of repository paths."""
    modules = [module_name(path) for path in test_files(root)]
    if any(must_run_all(path) for path in changed):
        return {'all': True, 'modules': modules,
                'reason': 'protected CI, fixture, or manifest path changed',
                'changed': changed}
    relevant = [path for path in changed if not is_documentation(path)]
    if not relevant:
        return {'all': False, 'modules': [],
                'reason': 'documentation-only changes', 'changed': changed}
    paths = test_files(root)
    census_files = census(root, paths)
    owner = {}
    candidates = set()
    for module, loaded in census_files.items():
        test_path = f'sup/tests/{module}.py'
        candidates.add(test_path)
        owner.setdefault(test_path, set()).add(module)
        for path in loaded:
            candidates.add(path)
            owner.setdefault(path, set()).add(module)
    selected = set()
    for path in relevant:
        path_modules = set(owner.get(path, ()))
        if path.startswith('sup/tests/test_') and path.endswith('.py'):
            path_modules.add(Path(path).stem)
        patterns = sorted({path, Path(path).name})
        matches = git_grep(root, patterns, candidates)
        for match in matches:
            path_modules.update(owner.get(match, ()))
        if not path_modules:
            return {'all': True, 'modules': modules,
                    'reason': 'changed source has no test reference',
                    'changed': changed}
        selected.update(path_modules)
    if not selected:
        return {'all': True, 'modules': modules,
                'reason': 'changed source has no test reference', 'changed': changed}
    return {'all': False, 'modules': sorted(selected),
            'reason': 'import census and literal references', 'changed': changed}


def select(root, base, head):
    """Return a conservative selection, using all tests when analysis fails."""
    modules = [module_name(path) for path in test_files(root)]
    try:
        changed = git_paths(root, 'diff', '--name-only', '-z', '--no-renames',
                            base, head)
        if not changed:
            return {'all': False, 'modules': [], 'reason': 'no changed paths',
                    'changed': []}
        if all(is_documentation(path) and not must_run_all(path)
               for path in changed):
            return {'all': False, 'modules': [],
                    'reason': 'documentation-only changes', 'changed': changed}
        # --no-renames reports additions/deletions as paths. Compare both trees
        # so a new or removed path always takes the full suite.
        for path in changed:
            before = subprocess.run(['git', '-C', str(root), 'cat-file', '-e',
                                     f'{base}:{path}'], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL).returncode == 0
            after = subprocess.run(['git', '-C', str(root), 'cat-file', '-e',
                                    f'{head}:{path}'], stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode == 0
            if before != after:
                return {'all': True, 'modules': modules,
                        'reason': 'new or deleted file changed', 'changed': changed}
        return select_paths(root, changed)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError,
            json.JSONDecodeError) as error:
        return {'all': True, 'modules': modules,
                'reason': f'analysis error: {error}', 'changed': []}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('base', nargs='?', default=os.environ.get('TRUSTED_PR_BASE'))
    parser.add_argument('head', nargs='?', default='HEAD')
    args = parser.parse_args()
    root = Path(os.environ.get('PILOT_SIZE_GIT_ROOT', ROOT)).resolve()
    if not args.base:
        result = {'all': True, 'modules': [module_name(path) for path in test_files(root)],
                  'reason': 'TRUSTED_PR_BASE is unset', 'changed': []}
    else:
        result = select(root, args.base, args.head)
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
