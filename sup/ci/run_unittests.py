"""Run every enforcement test, printing failures immediately and tracing stalls."""
import faulthandler
import json
from pathlib import Path
import stat
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
IMPORT_ROOTS = ['', 'sup', 'sup/tests']
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'sup'))
sys.path.insert(0, str(ROOT/'sup/tests'))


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


if __name__ == '__main__':
    faulthandler.enable()
    if len(sys.argv) == 3 and sys.argv[1] == '--selection-file':
        path = Path(sys.argv[2])
        info = path.lstat()
        if (
            path != ROOT / '.pilot-test-selection.json'
            or not stat.S_ISREG(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise SystemExit('selection file must be a regular mode-0600 file')
        value = json.loads(path.read_text())
        selection = value.get('modules') if isinstance(value, dict) else None
        if (
            not isinstance(selection, list)
            or not selection
            or any(
                not isinstance(name, str)
                or ('/' in name and name != 'e2e/smoke.py')
                or name.startswith('.')
                for name in selection
            )
            or len(selection) != len(set(selection))
        ):
            raise SystemExit('invalid selected module list')
        paths = [ROOT/'sup/tests'/name for name in selection]
        invalid_paths = any(
            path.is_symlink()
            or not path.resolve().is_relative_to(ROOT / 'sup/tests')
            or not path.is_file()
            or (
                name != 'e2e/smoke.py'
                and (not path.name.startswith('test_') or path.suffix != '.py')
            )
            for name, path in zip(selection, paths)
        )
        if invalid_paths:
            raise SystemExit('selection contains a non-test module')
        unittest_modules = [name for name in selection if name != 'e2e/smoke.py']
        if not unittest_modules:
            raise SystemExit('selection contains no unittest modules')
        suite = unittest.TestSuite()
        for name, path in zip(selection, paths):
            if name == 'e2e/smoke.py':
                continue
            suite.addTests(unittest.defaultTestLoader.loadTestsFromName(path.stem))
    elif len(sys.argv) != 1:
        raise SystemExit('usage: run_unittests.py [--selection-file PATH]')
    else:
        suite = unittest.defaultTestLoader.discover(str(ROOT/'sup/tests'), 'test_*.py')
    result = unittest.TextTestRunner(verbosity=2, resultclass=ImmediateResult).run(suite)
    raise SystemExit(not result.wasSuccessful())
