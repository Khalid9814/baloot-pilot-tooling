"""Behavior tests for the CI runner's typed failure registry."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
RUNNER_PATH = ROOT / 'sup/ci/run_unittests.py'


def load_runner():
    spec = importlib.util.spec_from_file_location('test_runner', RUNNER_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DummyTest(unittest.TestCase):
    def runTest(self):
        pass


class FakeResult:
    def __init__(self, successful):
        self.successful = successful

    def wasSuccessful(self):
        return self.successful


class ErrorRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runner = load_runner()
        from sup.ci.error_registry import GateError, GateFailure
        cls.GateError = GateError
        cls.GateFailure = GateFailure

    def run_main(self, environment, selector=None, successful=True):
        stdout = io.StringIO()
        stderr = io.StringIO()
        suite = unittest.TestSuite([DummyTest()])
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, environment, clear=True))
            stack.enter_context(patch.object(
                self.runner.unittest.defaultTestLoader, 'discover', return_value=suite))
            stack.enter_context(patch.object(
                self.runner.unittest, 'TextTestRunner',
                return_value=unittest.mock.Mock(run=lambda unused: FakeResult(successful))))
            if selector is not None:
                stack.enter_context(patch.object(
                    self.runner.subprocess, 'run', return_value=selector))
            stack.enter_context(contextlib.redirect_stdout(stdout))
            stack.enter_context(contextlib.redirect_stderr(stderr))
            code = self.runner.main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_registered_classes_match_current_runner_text(self):
        expected = {
            self.GateFailure.SHARD_FORMAT: (
                'shard-format', 2, 'PILOT_TEST_SHARD must be formatted as <i>/<n>'),
            self.GateFailure.SHARD_RANGE: (
                'shard-range', 2, 'PILOT_TEST_SHARD requires 1 <= i <= n <= 16'),
            self.GateFailure.SHARD_COUNT: (
                'shard-count', 2,
                'PILOT_TEST_SHARD cannot exceed the discovered module count'),
            self.GateFailure.SELECTOR_UNKNOWN: (
                'selector-unknown', 0, 'selector returned unknown test modules'),
            self.GateFailure.TESTS_FAILED: ('tests-failed', 1, ''),
        }
        actual = {
            failure: (failure.value.label, failure.exit_code, failure.message)
            for failure in self.GateFailure
        }
        self.assertEqual(actual, expected)

    def test_parse_shard_raises_registered_classes(self):
        cases = (
            ('x', self.GateFailure.SHARD_FORMAT),
            ('0/4', self.GateFailure.SHARD_RANGE),
            ('5/4', self.GateFailure.SHARD_RANGE),
            ('1/17', self.GateFailure.SHARD_RANGE),
            ('1/0', self.GateFailure.SHARD_RANGE),
        )
        for value, failure in cases:
            with self.subTest(value=value):
                with self.assertRaises(self.GateError) as raised:
                    self.runner.parse_shard(value)
                self.assertIs(raised.exception.failure, failure)
        self.assertEqual(self.runner.parse_shard('2/4'), (2, 4))

    def test_gate_error_is_a_value_error_with_the_message(self):
        error = self.GateError(self.GateFailure.SHARD_FORMAT)
        self.assertIsInstance(error, ValueError)
        self.assertEqual(str(error), self.GateFailure.SHARD_FORMAT.message)

    def test_main_reports_shard_format_on_stderr_with_exit_two(self):
        code, _, stderr = self.run_main({'PILOT_TEST_SHARD': 'x'})
        self.assertEqual(code, 2)
        self.assertEqual(
            stderr, 'run_unittests: PILOT_TEST_SHARD must be formatted as <i>/<n>\n')

    def test_main_reports_shard_range_on_stderr_with_exit_two(self):
        code, _, stderr = self.run_main({'PILOT_TEST_SHARD': '0/4'})
        self.assertEqual(code, 2)
        self.assertEqual(
            stderr, 'run_unittests: PILOT_TEST_SHARD requires 1 <= i <= n <= 16\n')

    def test_main_reports_shard_count_on_stderr_with_exit_two(self):
        code, _, stderr = self.run_main({'PILOT_TEST_SHARD': '1/2'})
        self.assertEqual(code, 2)
        self.assertEqual(
            stderr,
            'run_unittests: PILOT_TEST_SHARD cannot exceed the discovered module count\n')

    def test_main_reports_oversized_shard_integer_on_stderr_with_exit_two(self):
        cases = (
            ('oversized index', '9' * 5000 + '/1', '5000'),
            ('oversized count', '1/' + '9' * 5000, '5000'),
        )
        for name, value, digits in cases:
            with self.subTest(name=name):
                code, _, stderr = self.run_main({'PILOT_TEST_SHARD': value})
                self.assertEqual(code, 2)
                self.assertEqual(
                    stderr,
                    'run_unittests: Exceeds the limit (4300 digits) for integer string '
                    f'conversion: value has {digits} digits; '
                    'use sys.set_int_max_str_digits() to increase the limit\n')

    def test_second_value_error_handler_uses_plain_value_error_fallback(self):
        with patch.object(self.runner, 'select_modules', side_effect=ValueError('selection failed')):
            code, _, stderr = self.run_main({'PILOT_TEST_SHARD': '1/1'})
        self.assertEqual(code, 2)
        self.assertEqual(stderr, 'run_unittests: selection failed\n')

    def test_main_exit_code_follows_test_outcome(self):
        failed, _, _ = self.run_main({}, successful=False)
        passed, _, _ = self.run_main({}, successful=True)
        self.assertEqual(failed, self.GateFailure.TESTS_FAILED.exit_code)
        self.assertEqual(passed, 0)

    def test_selector_unknown_module_falls_back_with_registered_reason(self):
        completed = subprocess.CompletedProcess(
            ['selector'], 0, json.dumps({'reason': 'r', 'modules': ['unknown'], 'all': False}), '')
        code, stdout, _ = self.run_main({'TRUSTED_PR_BASE': 'base'}, completed)
        self.assertEqual(code, 0)
        self.assertIn('PILOT_TEST_SCOPE=full', stdout)
        self.assertIn(
            'reason=selector error, running all tests: selector returned unknown test modules',
            stdout)

    def test_selector_known_module_twin_stays_scoped(self):
        module_name = DummyTest.__module__.rsplit('.', 1)[-1]
        completed = subprocess.CompletedProcess(
            ['selector'], 0,
            json.dumps({'reason': 'r', 'modules': [module_name], 'all': False}), '')
        code, stdout, _ = self.run_main({'TRUSTED_PR_BASE': 'base'}, completed)
        self.assertEqual(code, 0)
        self.assertIn('PILOT_TEST_SCOPE=scoped', stdout)
        self.assertIn('reason=r', stdout)

    def test_selector_process_error_falls_back_with_registered_reason(self):
        with patch.object(self.runner.subprocess, 'run', side_effect=OSError('boom')):
            code, stdout, _ = self.run_main({'TRUSTED_PR_BASE': 'base'})
        self.assertEqual(code, 0)
        self.assertIn('reason=selector error, running all tests: boom', stdout)


if __name__ == '__main__':
    unittest.main()
