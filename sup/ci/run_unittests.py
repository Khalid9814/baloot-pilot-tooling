"""Run every enforcement test, printing failures immediately and tracing stalls."""
import faulthandler
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT/'sup'))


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
    suite = unittest.defaultTestLoader.discover(str(ROOT/'sup/tests'), 'test_*.py')
    result = unittest.TextTestRunner(verbosity=2, resultclass=ImmediateResult).run(suite)
    raise SystemExit(not result.wasSuccessful())
