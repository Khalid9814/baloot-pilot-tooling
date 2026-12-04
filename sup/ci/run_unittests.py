"""Run enforcement tests, optionally selecting whole modules for one CI shard."""
import faulthandler
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
TEST_ROOT = ROOT/'sup/tests'
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'sup'))

from sup.ci.error_registry import (
    GateError,
    GateFailure,
    exit_code,
    selector_fallback_reason,
    stderr_line,
)

# LIBRARY_ADMISSION: parsing | re@Python 3.12 | re.fullmatch | Python 3.12 re documentation | sup/ci/run_unittests.py
# LIBRARY_ADMISSION: process runner | subprocess@Python 3.12 | subprocess.run |
#   Python 3.12 subprocess documentation (2026-11-24) | sup/ci/run_unittests.py
# LIBRARY_ADMISSION: JSON parsing | json@Python 3.12 | json.loads |
#   Python 3.12 json documentation (2026-11-24) | sup/ci/run_unittests.py


class ImmediateResult(unittest.TextTestResult):
    def startTest(self, test):
        super().startTest(test)
        faulthandler.dump_traceback_later(120, repeat=True)

    def stopTest(self, test):
        faulthandler.cancel_dump_traceback_later()
        super().stopTest(test)

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.stream.writeln(self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self.stream.writeln(self._exc_info_to_string(err, test))

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            self.stream.writeln(self._exc_info_to_string(err, subtest))


def parse_shard(value):
    """Return the one-based shard and count, rejecting every malformed value."""
    if value is None:
        return None
    match = re.fullmatch(r'([0-9]+)/([0-9]+)', value)
    if match is None:
        raise GateError(GateFailure.SHARD_FORMAT)
    index, count = (int(part) for part in match.groups())
    if count < 1 or count > 16 or index < 1 or index > count:
        raise GateError(GateFailure.SHARD_RANGE)
    return index, count


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def group_test_modules(discovered):
    """Group discovered tests by module to preserve unittest fixtures."""
    modules = {}
    for test in flatten(discovered):
        module = test.__class__.__module__
        modules.setdefault(module, unittest.TestSuite()).addTest(test)
    return modules


def discover_test_modules(root=TEST_ROOT):
    """Discover tests and group complete modules to preserve unittest fixtures."""
    discovered = unittest.defaultTestLoader.discover(str(root), 'test_*.py')
    return group_test_modules(discovered)


def partition_modules(modules, count):
    """Greedily balance modules by source bytes, with stable name tie breaks."""
    shards = [[] for _ in range(count)]
    loads = [0 for _ in range(count)]
    weighted = []
    for module in sorted(modules):
        source = Path(sys.modules[module].__file__)
        weighted.append((source.stat().st_size, module))
    for weight, module in sorted(weighted, key=lambda item: (-item[0], item[1])):
        target = min(range(count), key=lambda shard: (loads[shard], shard))
        shards[target].append(module)
        loads[target] += weight
    return tuple(tuple(sorted(shard)) for shard in shards)


def select_modules(modules, value, scoped=False):
    selection = parse_shard(value)
    names = list(modules)
    if selection is None:
        return names
    if not names:
        return []
    index, count = selection
    if len(names) < count and not scoped:
        raise GateError(GateFailure.SHARD_COUNT)
    return list(partition_modules(modules, count)[index-1])


def main():
    try:
        selection = parse_shard(os.environ.get('PILOT_TEST_SHARD'))
    except ValueError as error:
        print(stderr_line(error), end='', file=sys.stderr)
        return exit_code(error)
    discovered = unittest.defaultTestLoader.discover(str(TEST_ROOT), 'test_*.py')
    modules = group_test_modules(discovered)
    scoped = os.environ.get('PILOT_TEST_SCOPE') != 'full' and bool(
        os.environ.get('TRUSTED_PR_BASE'))
    reason = 'full test scope requested' if os.environ.get('PILOT_TEST_SCOPE') == 'full' else 'trusted base unset'
    if scoped:
        try:
            completed = subprocess.run(
                [sys.executable, '-B', str(ROOT/'sup/ci/select_tests.py'),
                 os.environ['TRUSTED_PR_BASE']],
                cwd=ROOT, check=True, capture_output=True, text=True, timeout=180,
                env=os.environ.copy(),
            )
            scope = json.loads(completed.stdout)
            reason = scope['reason']
            requested = set(scope['modules']) if not scope['all'] else {
                name.rsplit('.', 1)[-1] for name in modules
            }
            names = [name for name in modules
                     if name.rsplit('.', 1)[-1] in requested]
            if requested - {name.rsplit('.', 1)[-1] for name in names}:
                raise GateError(GateFailure.SELECTOR_UNKNOWN)
            modules = {name: modules[name] for name in names}
        except (OSError, ValueError, KeyError, subprocess.SubprocessError,
                json.JSONDecodeError) as error:
            reason = selector_fallback_reason(error)
            modules = group_test_modules(discovered)
            scoped = False
    try:
        selected = select_modules(
            modules, os.environ.get('PILOT_TEST_SHARD'), scoped=scoped)
    except ValueError as error:
        print(stderr_line(error), end='', file=sys.stderr)
        return exit_code(error)
    label = 'all' if selection is None else f'{selection[0]}/{selection[1]}'
    print(f'PILOT_TEST_SCOPE={"scoped" if scoped else "full"} '
          f'modules={len(selected)} reason={reason} shard={label}: '
          f'{", ".join(selected)}', flush=True)
    suite = unittest.TestSuite()
    if selection is None and not scoped:
        suite = discovered
    else:
        for module in selected:
            suite.addTests(modules[module])
    result = unittest.TextTestRunner(verbosity=2, resultclass=ImmediateResult).run(suite)
    return 0 if result.wasSuccessful() else GateFailure.TESTS_FAILED.exit_code


if __name__ == '__main__':
    faulthandler.enable()
    raise SystemExit(main())
