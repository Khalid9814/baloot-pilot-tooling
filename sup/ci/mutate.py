#!/usr/bin/env python3
"""Run isolated source mutations and report whether configured tests kill them."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
INPUT_MAX_BYTES = 1_048_576
MAX_MUTANTS = 256
MAX_MODULES = 64
MAX_TREE_BYTES = 268435456
MAX_TREE_FILES = 20000
CAPTURE_BYTES = 65536
RESULT_MAX_BYTES = 1_048_576
ACTIVE_CHILDREN = []
CANCELLED = threading.Event()
CHILD_LOCK = threading.RLock()
LAUNCHING = False
sys.path.insert(0, str(ROOT / 'sup'))
from repair_lifecycle import records


class Refusal(Exception):
    def __init__(self, message):
        self.message = message


def fail(message):
    raise Refusal(message)


def duplicate_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Refusal('mutate: invalid input: duplicate JSON key')
        result[key] = value
    return result


def read_input(path):
    try:
        raw = records.read(path, INPUT_MAX_BYTES)
    except ValueError:
        fail('mutate: input must be a regular file no larger than 1048576 bytes')
    except OSError as error:
        if error.errno == errno.ELOOP:
            fail('mutate: input must be a regular file no larger than 1048576 bytes')
        fail('mutate: cannot read input file')
    if raw is None:
        fail('mutate: cannot read input file')
    try:
        value = raw.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        fail('mutate: input must be UTF-8')
    try:
        parsed = json.loads(value, object_pairs_hook=duplicate_pairs)
    except Refusal:
        raise
    except RecursionError:
        fail('mutate: invalid input: unsupported JSON depth')
    except ValueError:
        fail('mutate: invalid input: malformed JSON')
    if not isinstance(parsed, dict):
        fail('mutate: invalid input: expected object root')
    return parsed


def has_surrogate(value):
    return any(0xD800 <= ord(char) <= 0xDFFF for char in value)


def tracked_index(root):
    completed = subprocess.run(
        ['git', '-C', str(root), 'ls-files', '-s', '-z'],
        check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    result = {}
    for record in completed.stdout.split(b'\0'):
        if not record:
            continue
        head, raw_path = record.split(b'\t', 1)
        mode = head.split()[0].decode('ascii')
        result[raw_path.decode('utf-8')] = mode
    return result


def open_tracked(root, relative, limit=MAX_TREE_BYTES):
    parts = relative.split('/')
    descriptor = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                            dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                       dir_fd=descriptor)
        try:
            info = os.fstat(leaf)
            if not stat.S_ISREG(info.st_mode):
                raise OSError(errno.EINVAL, 'not a regular file')
            data = bytearray()
            while True:
                chunk = os.read(leaf, min(65536, limit + 1 - len(data)))
                if not chunk:
                    return bytes(data), stat.S_IMODE(info.st_mode)
                data.extend(chunk)
                if len(data) > limit:
                    raise Refusal('mutate: invalid input: resource limit exceeded')
        finally:
            os.close(leaf)
    finally:
        os.close(descriptor)


def allowed_source(path):
    parts = path.split('/')
    suffix = Path(path).suffix
    if suffix not in ('.py', '.sh') or any(not part for part in parts):
        return False
    if '..' in parts or '.git' in parts or '__pycache__' in parts:
        return False
    if len(parts) == 1:
        return True
    return parts[0] == 'sup' and not path.startswith('sup/tests/')


def read_snapshot(root, index):
    selected = []
    total = 0
    for path, mode in sorted(index.items()):
        if path.startswith(('.git/',)) or '/__pycache__/' in path or path.startswith('__pycache__/'):
            continue
        if len(selected) >= MAX_TREE_FILES:
            fail('mutate: invalid input: resource limit exceeded')
        remaining = MAX_TREE_BYTES - total
        try:
            data, actual_mode = open_tracked(root, path, remaining)
        except Refusal:
            raise
        except OSError:
            fail('mutate: invalid input: invalid mutation record')
        total += len(data)
        selected.append((path, data, actual_mode))
    return selected


def validate(value, root):
    if set(value) != {'mutations', 'tests'}:
        fail('mutate: invalid input: expected exactly mutations and tests')
    mutations = value['mutations']
    modules = value['tests']
    if not isinstance(mutations, list) or not mutations:
        fail('mutate: invalid input: invalid mutation record')
    if not isinstance(modules, list) or not modules:
        fail('mutate: invalid input: invalid test module')
    if len(mutations) > MAX_MUTANTS or len(modules) > MAX_MODULES:
        fail('mutate: invalid input: resource limit exceeded')
    try:
        index = tracked_index(root)
    except (OSError, subprocess.SubprocessError):
        fail('mutate: invalid input: invalid mutation record')
    snapshot = read_snapshot(root, index)
    sources = {path: (data, mode) for path, data, mode in snapshot}
    seen = set()
    normalized = []
    for item in mutations:
        required = {'id', 'path', 'old', 'new'}
        if not isinstance(item, dict) or set(item) not in (required, required | {'test'}):
            fail('mutate: invalid input: invalid mutation record')
        identifier, path, old, new = (item[key] for key in ('id', 'path', 'old', 'new'))
        if any(not isinstance(part, str) or has_surrogate(part)
               for part in (identifier, path, old, new)) or not old or not new:
            fail('mutate: invalid input: invalid mutation record')
        if re.fullmatch(r'[A-Z][A-Z0-9_]{0,63}', identifier) is None:
            fail('mutate: invalid input: invalid mutation record')
        test = item.get('test')
        if 'test' in item:
            pattern = r'(sup\.tests\.test_[A-Za-z0-9_]+)\.([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)'
            match = re.fullmatch(pattern, test) if isinstance(test, str) else None
            if match is None or match.group(1) not in modules:
                fail('mutate: invalid input: invalid mutation record')
        if identifier in seen:
            fail('mutate: invalid input: duplicate mutation id')
        seen.add(identifier)
        if not allowed_source(path) or path not in index or index[path] not in ('100644', '100755'):
            fail('mutate: invalid input: invalid mutation record')
        if path not in sources:
            fail('mutate: invalid input: invalid mutation record')
        source, mode = sources[path]
        normalized.append((identifier, path, old, new, source, mode, None, test))
    for name in modules:
        if not isinstance(name, str) or re.fullmatch(r'sup\.tests\.test_[A-Za-z0-9_]+', name) is None:
            fail('mutate: invalid input: invalid test module')
        module_path = name.replace('.', '/') + '.py'
        if module_path not in index or index[module_path] not in ('100644', '100755'):
            fail('mutate: invalid input: invalid test module')
    return normalized, modules, index, snapshot


def copy_tree(root, destination, index, snapshot=None):
    selected = read_snapshot(root, index) if snapshot is None else snapshot
    for path, data, mode in selected:
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        target.chmod(mode)
    return selected


def drain(stream, retained, deadline):
    try:
        descriptor = stream.fileno()
    except (AttributeError, OSError, ValueError):
        descriptor = None
    if descriptor is not None:
        os.set_blocking(descriptor, False)
    while True:
        if time.monotonic() >= deadline:
            break
        try:
            chunk = stream.read(8192) if descriptor is None else os.read(descriptor, 8192)
        except BlockingIOError:
            time.sleep(0.01)
            continue
        if not chunk:
            break
        remaining = CAPTURE_BYTES - len(retained)
        if remaining > 0:
            retained.extend(chunk[:remaining])


CHILD_SOURCE = '''
import json
import sys
import unittest

result_path = sys.argv[1]
modules = sys.argv[2:]
loader = unittest.TestLoader()
failed = []
errored = []

class Result(unittest.TextTestResult):
    def addFailure(self, test, err):
        failed.append(test.id())
        super().addFailure(test, err)

    def addSubTest(self, test, subtest, err):
        if err is not None:
            if issubclass(err[0], test.failureException):
                failed.append(test.id())
            else:
                errored.append(test.id())
        super().addSubTest(test, subtest, err)

    def addError(self, test, err):
        errored.append(test.id())
        super().addError(test, err)

    def addSkip(self, test, reason):
        errored.append(test.id())
        super().addSkip(test, reason)

    def addExpectedFailure(self, test, err):
        errored.append(test.id())
        super().addExpectedFailure(test, err)

    def addUnexpectedSuccess(self, test):
        errored.append(test.id())
        super().addUnexpectedSuccess(test)

class Runner(unittest.TextTestRunner):
    resultclass = Result

    def run(self, test):
        result = super().run(test)
        with open(result_path, 'w', encoding='utf-8') as stream:
            json.dump({'load_errors': len(loader.errors), 'failed': failed, 'errored': errored}, stream)
        return result

unittest.main(module=None, argv=['unittest', *modules], testRunner=Runner,
              testLoader=loader, exit=True)
'''


def child(root, modules, timeout, run_root):
    global LAUNCHING
    home = run_root / 'home'
    temp = run_root / 'tmp'
    home.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)
    environment = {
        'PATH': os.environ.get('PATH', ''),
        'LANG': os.environ.get('LANG', 'C.UTF-8'),
        'PYTHONDONTWRITEBYTECODE': '1',
        'HOME': str(home),
        'TMPDIR': str(temp),
    }
    deadline = time.monotonic() + timeout
    process = None
    readers = []
    try:
        with CHILD_LOCK:
            if CANCELLED.is_set():
                raise ChildTerminated()
            launching = threading.current_thread() is threading.main_thread()
            LAUNCHING = launching
            try:
                process = subprocess.Popen(
                    [sys.executable, '-B', '-c', CHILD_SOURCE,
                     str(run_root / 'result.json'), *modules], cwd=root,
                    env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    start_new_session=True)
                ACTIVE_CHILDREN.append(process)
            finally:
                LAUNCHING = False
            if launching and CANCELLED.is_set():
                raise ChildTerminated()
        output = [bytearray(), bytearray()]
        readers = [threading.Thread(target=drain, args=(process.stdout, output[0], deadline)),
                   threading.Thread(target=drain, args=(process.stderr, output[1], deadline))]
        for reader in readers:
            reader.start()
        code = process.wait(timeout=max(0, deadline - time.monotonic()))
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
        code = None
    except (KeyboardInterrupt, ChildTerminated):
        if process is not None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        raise
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    finally:
        for reader in readers:
            if reader.ident is not None:
                reader.join()
        if process is not None:
            with CHILD_LOCK:
                if process in ACTIVE_CHILDREN:
                    ACTIVE_CHILDREN.remove(process)
            process.stdout.close()
            process.stderr.close()
    return code, tuple(bytes(item) for item in output)


class ChildTerminated(Exception):
    pass


def write_mutant(destination, mutation):
    identifier, path, old, new, original, mode, source_error = mutation[:7]
    if source_error:
        return 'apply-error'
    try:
        text = original.decode('utf-8', errors='strict')
    except UnicodeDecodeError:
        return 'apply-error'
    if text.count(old) != 1:
        return 'apply-error'
    changed = text.replace(old, new, 1).encode('utf-8')
    target = destination / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(changed)
    target.chmod(mode)
    if path.endswith('.py'):
        check = subprocess.run([sys.executable, '-B', '-m', 'py_compile', str(target)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if check.returncode:
            return 'apply-error'
    if path.endswith('.sh'):
        check = subprocess.run(['bash', '-n', str(target)],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if check.returncode:
            return 'apply-error'
    return None


def read_result(path):
    try:
        raw = records.read(path, RESULT_MAX_BYTES)
        if raw is None:
            return None
        result = json.loads(raw.decode('utf-8', errors='strict'))
    except (OSError, ValueError, RecursionError):
        return None
    if (not isinstance(result, dict) or set(result) != {'load_errors', 'failed', 'errored'} or
            type(result['load_errors']) is not int or result['load_errors'] < 0):
        return None
    if any(not isinstance(result[key], list) or
           any(not isinstance(item, str) for item in result[key]) for key in ('failed', 'errored')):
        return None
    return result


def decide(code, result, intended):
    if code is None:
        return 'killed-by-timeout'
    if result is None:
        return 'no-result'
    if code == 0 and (result['load_errors'] or result['failed']):
        return 'no-result'
    if result['load_errors'] > 0:
        return 'load-error'
    if (intended is None and result['failed']) or intended in result['failed']:
        return 'killed'
    if intended in result['errored']:
        return 'test-error'
    if result['failed'] or result['errored'] or code != 0:
        return 'unrelated-failure'
    return 'SURVIVED'


def run_one(root, modules, mutation, timeout, parent, snapshot, index, intended=None):
    with tempfile.TemporaryDirectory(prefix='mutant-', dir=parent) as name:
        run_root = Path(name)
        destination = run_root / 'tree'
        destination.mkdir()
        if CANCELLED.is_set():
            raise ChildTerminated()
        copy_tree(root, destination, index, snapshot)
        error = write_mutant(destination, mutation)
        if error:
            return error
        code, _ = child(destination, modules, timeout, run_root)
        return decide(code, read_result(run_root / 'result.json'), intended)


def baseline(root, modules, index, timeout, parent, snapshot):
    with tempfile.TemporaryDirectory(prefix='baseline-', dir=parent) as name:
        run_root = Path(name)
        destination = run_root / 'tree'
        destination.mkdir()
        copy_tree(root, destination, index, snapshot)
        code, _ = child(destination, modules, timeout, run_root)
        return code


class ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise argparse.ArgumentError(None, message)


def parser():
    result = ArgumentParser(add_help=False, exit_on_error=False)
    result.add_argument('input', nargs='?')
    result.add_argument('--workers', type=int, default=2)
    result.add_argument('--timeout', type=int, default=60)
    return result


def main(argv=None):
    try:
        args = parser().parse_args(argv)
    except (SystemExit, argparse.ArgumentError):
        print('mutate: invalid arguments', file=sys.stderr)
        return 2
    if args.input is None or not 1 <= args.workers <= 8 or not 1 <= args.timeout <= 120:
        print('mutate: invalid arguments', file=sys.stderr)
        return 2
    try:
        value = read_input(args.input)
        mutations, modules, index, snapshot = validate(value, ROOT)
    except Refusal as error:
        print(error.message, file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory(prefix='mutate-') as parent:
        def terminate(signum, frame):
            CANCELLED.set()
            with CHILD_LOCK:
                for process in tuple(ACTIVE_CHILDREN):
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            if not LAUNCHING:
                raise ChildTerminated()

        CANCELLED.clear()
        previous = signal.signal(signal.SIGTERM, terminate)
        previous_interrupt = signal.signal(signal.SIGINT, terminate)
        try:
            try:
                result = baseline(ROOT, modules, index, args.timeout, parent, snapshot)
            except Refusal as error:
                print(error.message, file=sys.stderr)
                return 2
            except (OSError, subprocess.SubprocessError, ChildTerminated, KeyboardInterrupt):
                result = None
            if result != 0:
                print('mutate: baseline failed; no mutant verdicts are valid', file=sys.stderr)
                return 3

            def execute(mutation):
                return run_one(ROOT, modules, mutation, args.timeout, parent, snapshot, index, mutation[7])

            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                try:
                    results = list(pool.map(execute, mutations))
                except KeyboardInterrupt:
                    CANCELLED.set()
                    with CHILD_LOCK:
                        for process in tuple(ACTIVE_CHILDREN):
                            try:
                                os.killpg(process.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                    raise
        except (KeyboardInterrupt, ChildTerminated):
            print('mutate: baseline failed; no mutant verdicts are valid', file=sys.stderr)
            return 3
        finally:
            signal.signal(signal.SIGTERM, previous)
            signal.signal(signal.SIGINT, previous_interrupt)
            CANCELLED.clear()
    rows = ['id | result', '-- | ------']
    rows.extend(f'{mutation[0]} | {result}' for mutation, result in zip(mutations, results))
    print('\n'.join(rows))
    return int(any(result not in ('killed', 'killed-by-timeout') for result in results))


if __name__ == '__main__':
    raise SystemExit(main())
