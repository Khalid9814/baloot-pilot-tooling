"""Test mutation verdicts against the intended unittest result."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest

from sup.tests.test_ci_mutate import MutateTests


class VerdictTests(unittest.TestCase):
    setUp = MutateTests.setUp
    tearDown = MutateTests.tearDown
    config = MutateTests.config
    invoke = MutateTests.invoke

    def invoke_test(self, source, *, named=True, mutation=None, timeout=10):
        test_file = self.root / 'sup/tests/test_probe.py'
        test_file.write_text(source, encoding='utf-8')
        subprocess.run(['git', '-C', str(self.root), 'add', '.'], check=True)
        record = mutation or dict(id='CHANGE', path='sup/ci/subject.py', old='before', new='after')
        if named:
            record['test'] = 'sup.tests.test_probe.Probe.test_value'
        result = self.invoke({'mutations': [record], 'tests': ['sup.tests.test_probe']}, timeout=timeout)
        return result

    def test_named_assertion_failure_is_killed(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n'
                  ' def test_value(self): self.assertEqual(subject.VALUE, "before")\n')
        result = self.invoke_test(source)
        expected = 'id | result\n-- | ------\nCHANGE | killed\n'
        self.assertEqual((result.returncode, result.stdout.decode()), (0, expected))

    def test_other_test_failing_is_not_a_kill(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n def test_value(self): pass\n'
                  ' def test_other(self):\n  if subject.VALUE == "after": self.fail()\n')
        result = self.invoke_test(source)
        self.assertIn('CHANGE | unrelated-failure', result.stdout.decode())
        self.assertEqual(result.returncode, 1)

    def test_unnamed_record_needs_an_assertion_failure(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n def test_value(self):\n'
                  '  if subject.VALUE == "after": raise RuntimeError()\n')
        result = self.invoke_test(source, named=False)
        self.assertIn('CHANGE | unrelated-failure', result.stdout.decode())

    def test_import_error_is_load_error(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'if subject.VALUE == "after": import missing_dependency_xyz\n'
                  'class Probe(unittest.TestCase):\n def test_value(self): pass\n')
        (self.root / 'sup/tests/test_probe.py').write_text(source)
        result = self.invoke()
        self.assertIn('CHANGE | load-error', result.stdout.decode())
        self.assertEqual(result.returncode, 1)

    def test_non_import_load_crash_is_no_result(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'if subject.VALUE == "after": 1 // 0\n'
                  'class Probe(unittest.TestCase):\n def test_value(self): pass\n')
        (self.root / 'sup/tests/test_probe.py').write_text(source)
        result = self.invoke()
        self.assertIn('CHANGE | no-result', result.stdout.decode())

    def test_named_test_exception_is_test_error(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n def test_value(self):\n'
                  '  if subject.VALUE == "after": raise RuntimeError()\n')
        result = self.invoke_test(source)
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | test-error\n'))

    def test_named_unexpected_success_is_test_error(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n @unittest.expectedFailure\n'
                  ' def test_value(self): self.assertEqual(subject.VALUE, "after")\n')
        result = self.invoke_test(source)
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | test-error\n'))

    def test_subtest_outcomes_distinguish_error_failure_and_pass(self):
        cases = (
            ('if subject.VALUE == "after":\n'
             '    raise RuntimeError("subtest error")',
             1, 'test-error'),
            ('self.assertEqual(subject.VALUE, "before")', 0, 'killed'),
            ('pass', 1, 'SURVIVED'),
        )
        for body, status, verdict in cases:
            with self.subTest(verdict=verdict):
                source = ('import unittest\nfrom sup.ci import subject\n'
                          'class Probe(unittest.TestCase):\n def test_value(self):\n'
                          '  with self.subTest(value=1):\n'
                          + ''.join('   ' + line + '\n' for line in body.splitlines()))
                result = self.invoke_test(source)
                expected = f'id | result\n-- | ------\nCHANGE | {verdict}\n'
                self.assertEqual((result.returncode, result.stdout.decode()), (status, expected))

    def test_skip_outcome_is_test_error(self):
        source = ('import unittest\nfrom sup.ci import subject\n'
                  '@unittest.skipIf(subject.VALUE == "after", "mutant skipped")\n'
                  'class Probe(unittest.TestCase):\n'
                  ' def test_value(self):\n  pass\n')
        result = self.invoke_test(source)
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | test-error\n'))

    def test_expected_failure_is_test_error(self):
        expected_failure = ('import unittest\nfrom sup.ci import subject\n'
                            'class Probe(unittest.TestCase):\n @unittest.expectedFailure\n'
                            ' def test_value(self):\n'
                            '  with self.subTest(value=1):\n'
                            '   self.fail("expected failure")\n')
        result = self.invoke_test(expected_failure)
        self.assertEqual((result.returncode, result.stdout.decode()),
                         (1, 'id | result\n-- | ------\nCHANGE | test-error\n'))

    def test_crash_without_result_is_no_result(self):
        source = ('import os, unittest\nfrom sup.ci import subject\n'
                  'if subject.VALUE == "after": os._exit(7)\n'
                  'class Probe(unittest.TestCase):\n def test_value(self): pass\n')
        (self.root / 'sup/tests/test_probe.py').write_text(source)
        result = self.invoke()
        self.assertIn('CHANGE | no-result', result.stdout.decode())

    def test_clean_result_with_nonzero_exit_is_not_survived(self):
        source = ('import atexit, os, unittest\nfrom sup.ci import subject\n'
                  'class Probe(unittest.TestCase):\n def test_value(self): pass\n'
                  'if subject.VALUE == "after": atexit.register(os._exit, 9)\n')
        result = self.invoke_test(source)
        self.assertIn('CHANGE | unrelated-failure', result.stdout.decode())

    def test_decide_table(self):
        from sup.ci.mutate import decide
        good = dict(load_errors=0, failed=[], errored=[])
        cases = (
            (None, None, 'x', 'killed-by-timeout'),
            (1, None, 'x', 'no-result'),
            (1, dict(load_errors=1, failed=[], errored=[]), 'x', 'load-error'),
            (0, dict(load_errors=1, failed=[], errored=[]), 'x', 'no-result'),
            (1, dict(load_errors=0, failed=['x'], errored=[]), 'x', 'killed'),
            (1, dict(load_errors=0, failed=['other'], errored=[]), 'x', 'unrelated-failure'),
            (0, dict(load_errors=0, failed=['x'], errored=[]), 'x', 'no-result'),
            (0, dict(load_errors=0, failed=['other'], errored=[]), 'x', 'no-result'),
            (1, dict(load_errors=0, failed=['other'], errored=['x']), 'x', 'test-error'),
            (1, dict(load_errors=0, failed=[], errored=['x']), 'x', 'test-error'),
            (0, dict(load_errors=0, failed=[], errored=['x']), 'x', 'test-error'),
            (1, dict(load_errors=0, failed=[], errored=['other']), 'x', 'unrelated-failure'),
            (0, dict(load_errors=0, failed=[], errored=['other']), 'x', 'unrelated-failure'),
            (1, dict(load_errors=0, failed=['x'], errored=['x']), 'x', 'killed'),
            (1, dict(load_errors=0, failed=['x'], errored=[]), None, 'killed'),
            (1, good, 'x', 'unrelated-failure'),
            (0, good, 'x', 'SURVIVED'),
        )
        for code, result, intended, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(decide(code, result, intended), expected)

    def test_invalid_test_field_refuses(self):
        from sup.ci import mutate
        record = dict(id='X', path='sup/ci/subject.py', old='before', new='after')
        for test in (1, 'bad', 'sup.tests.test_missing.Probe.test_value',
                     'sup.tests.test_probe.bad-class.test_value',
                     'sup.tests.test_probe.Probe.test_value.trailing',
                     'sup.tests.test_probe.Probe.', None):
            with self.subTest(test=test):
                candidate = dict(record, test=test)
                with self.assertRaises(mutate.Refusal) as caught:
                    mutate.validate({'mutations': [candidate], 'tests': ['sup.tests.test_probe']}, self.root)
                self.assertEqual(caught.exception.message,
                                 'mutate: invalid input: invalid mutation record')
        for extra in ({'test': 'sup.tests.test_probe.Probe.test_value', 'extra': 1},
                      {'test': 'sup.tests.test_probe.Probe.test_value', 'other': 2}):
            with self.subTest(extra=extra):
                candidate = dict(record, **extra)
                with self.assertRaises(mutate.Refusal) as caught:
                    mutate.validate({'mutations': [candidate], 'tests': ['sup.tests.test_probe']}, self.root)
                self.assertEqual(caught.exception.message,
                                 'mutate: invalid input: invalid mutation record')
        for field in ('id', 'path'):
            candidate = dict(record)
            del candidate[field]
            with self.subTest(field=field), self.assertRaises(mutate.Refusal) as caught:
                mutate.validate({'mutations': [candidate], 'tests': ['sup.tests.test_probe']}, self.root)
            self.assertEqual(caught.exception.message,
                             'mutate: invalid input: invalid mutation record')


class ReadResultTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'result.json'
        from sup.ci.mutate import RESULT_MAX_BYTES
        self.cap = RESULT_MAX_BYTES

    def tearDown(self):
        self.temp.cleanup()

    def test_cap_is_literal_and_valid_result_is_accepted(self):
        from sup.ci.mutate import read_result, RESULT_MAX_BYTES
        self.assertEqual(RESULT_MAX_BYTES, 1_048_576)
        self.path.write_text('{"load_errors":0,"failed":[],"errored":[]}', encoding='utf-8')
        self.assertEqual(read_result(self.path), dict(load_errors=0, failed=[], errored=[]))

    def test_exact_cap_accepted_and_cap_plus_one_refused(self):
        from sup.ci.mutate import read_result
        value = '{"load_errors":0,"failed":[],"errored":[]}'
        self.path.write_text(value + ' ' * (self.cap - len(value)), encoding='utf-8')
        self.assertIsNotNone(read_result(self.path))
        self.path.write_text(value + ' ' * (self.cap + 1 - len(value)), encoding='utf-8')
        self.assertIsNone(read_result(self.path))

    def test_absent_file_gives_none(self):
        from sup.ci.mutate import read_result
        self.assertIsNone(read_result(self.path))

    def test_non_regular_paths_refused(self):
        from sup.ci.mutate import read_result
        folder = self.path.parent / 'directory'
        folder.mkdir()
        fifo = self.path.parent / 'fifo'
        os.mkfifo(fifo)
        link = self.path.parent / 'link'
        link.symlink_to(folder)
        dangling = self.path.parent / 'dangling'
        dangling.symlink_to(self.path.parent / 'missing')
        for path in (folder, fifo, link, dangling):
            result = []
            thread = threading.Thread(target=lambda item=path: result.append(read_result(item)))
            thread.start()
            thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(result, [None])

    def test_strict_utf8_and_json_shapes(self):
        from sup.ci.mutate import read_result
        valid = b'{"load_errors":0,"failed":["x"],"errored":[]}'
        for raw in (valid.replace(b'"x"', b'"\xff"'), valid.decode().encode('utf-16'),
                    b'[1]', b'null', b'[' * 20000 + b']' * 20000,
                    b'{"load_errors":0,"failed":[],"errored":[],"extra":1}',
                    b'{"load_errors":true,"failed":[],"errored":[]}',
                    b'{"load_errors":-1,"failed":[],"errored":[]}',
                    b'{"load_errors":0,"failed":null,"errored":[]}',
                    b'{"load_errors":0,"failed":"x","errored":[]}',
                    b'{"load_errors":0,"failed":[],"errored":"x"}',
                    b'{"load_errors":0,"failed":[],"errored":[1]}',
                    b'{"load_errors":0,"failed":[]}',
                    b'{"load_errors":0,"failed":[1],"errored":[]}'):
            with self.subTest(raw=raw):
                self.path.write_bytes(raw)
                self.assertIsNone(read_result(self.path))


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(VerdictTests))
    suite.addTests(loader.loadTestsFromTestCase(ReadResultTests))
    return suite


if __name__ == '__main__':
    unittest.main()
