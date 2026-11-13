"""Deleted FD annotations still require a resolved, permitted successful open."""
import json
import unittest

from sup.tests import test_isolation as fixtures
from isolation_audit import access_events, seal, verify


class DeletedOpenTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.EvidenceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root = self.fixture.root
        self.original = self.fixture.trace.read_text()
        self.path = self.fixture.config['codex_home'] + '/.claude.json.lock'

    def check_open(self, call, complete=True):
        self.fixture.trace.write_text(self.original)
        self.fixture.add_trace_line('3.100 ' + call)
        events, actual = access_events(self.root, self.fixture.config, 'prove')
        self.assertEqual(actual, complete)
        # Even a forged launcher completeness claim must pass raw rederivation.
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.fixture.config, 'test-run', 'prove', 0, True)
        return next(e for e in events if e['time'] == '3.100')

    def test_deleted_lock_directory_is_a_successful_visible_open(self):
        # WD2-PRE-ENV trace.1363559:73, with only time and private home replaced.
        row = self.check_open('openat(AT_FDCWD</tmp/pilot-position-9l51a2xa>, "' + self.path +
                              '", O_RDONLY|O_LARGEFILE|O_CLOEXEC|O_PATH) = 17<' + self.path + '>(deleted)')
        self.assertEqual(row['path'], self.path)
        self.assertTrue(row['opened'])
        self.assertFalse(row['would_deny'])
        self.assertTrue(row['raw'].endswith('>(deleted)'))
        verify(self.root)

    def test_deleted_file_annotations_for_all_open_calls(self):
        for call in ('open("alias", O_RDONLY)',
                     'openat(AT_FDCWD, "alias", O_RDONLY)',
                     'openat2(AT_FDCWD, "alias", {flags=O_RDONLY, resolve=0}, 24)'):
            with self.subTest(call=call):
                row = self.check_open(call + ' = 3<' + self.path + '>(deleted)')
                self.assertEqual(row['path'], self.path)
                self.assertTrue(row['opened'])
                verify(self.root)

    def test_deleted_outside_annotation_cannot_hide_behind_visible_attempt(self):
        for attempted in (self.path, '/dev/fd/63', '/proc/self/fd/63'):
            with self.subTest(attempted=attempted):
                row = self.check_open('openat(AT_FDCWD, "' + attempted +
                                      '", O_RDONLY) = 3</outside/secret>(deleted)')
                self.assertEqual(row['path'], '/outside/secret')
                self.assertTrue(row['opened'] and row['would_deny'])
                with self.assertRaisesRegex(ValueError, 'escaped'):
                    verify(self.root)

    def test_literal_deleted_text_in_filename_is_preserved(self):
        path = self.path + ' (deleted)'
        for suffix in ('', '(deleted)'):
            with self.subTest(suffix=suffix):
                row = self.check_open('openat(AT_FDCWD, "alias", O_RDONLY) = 3<' + path + '>' + suffix)
                self.assertEqual(row['path'], path)
                self.assertTrue(row['opened'])
                verify(self.root)

    def test_unknown_or_ambiguous_deleted_results_stay_incomplete(self):
        for result in ('3(deleted)', '3<relative>(deleted)',
                       '3<pipe:[123]>(deleted)', '-1<' + self.path + '>(deleted)',
                       '3<' + self.path + '>(deleted) extra',
                       '3<' + self.path + '>(deleted', '???(deleted)'):
            with self.subTest(result=result):
                self.check_open('openat(AT_FDCWD, "/dev/fd/63", O_RDONLY) = ' + result, False)
                with self.assertRaisesRegex(ValueError, 'syscall log is incomplete'):
                    verify(self.root)

    def test_deleted_annotation_does_not_waive_terminal_or_child_coverage(self):
        self.check_open('openat(AT_FDCWD, "alias", O_RDONLY) = 3<' + self.path + '>(deleted)')
        good = self.fixture.trace.read_text()
        for bad in (good.rsplit('4.000', 1)[0], good[:-1],
                    good.replace('4.000 +++', '3.200 clone(child_stack=NULL, flags=SIGCHLD) = 999\n4.000 +++')):
            with self.subTest(bad=bad):
                self.fixture.trace.write_text(bad)
                events, complete = access_events(self.root, self.fixture.config, 'prove')
                self.assertFalse(complete)
                (self.root / 'access.json').write_text(json.dumps(events))
                seal(self.root, self.fixture.config, 'test-run', 'prove', 0, True)
                with self.assertRaisesRegex(ValueError, 'syscall log is incomplete'):
                    verify(self.root)

    def test_balanced_device_annotation_and_result_text_inside_arguments(self):
        row=self.check_open('openat(AT_FDCWD, "fake ) = 9</outside>", O_RDONLY) = 3</dev/null<char 1:3>>')
        self.assertEqual(row['path'],'/dev/null<char 1:3>')
        self.assertTrue(row['opened']);verify(self.root)

    def test_parentheses_in_resolved_directory_do_not_end_the_syscall(self):
        row=self.check_open('openat(AT_FDCWD</tmp/directory)>, "alias", O_RDONLY) = 3<'+self.path+'>(deleted)')
        self.assertEqual(row['path'],self.path);verify(self.root)


if __name__ == '__main__':
    unittest.main()
