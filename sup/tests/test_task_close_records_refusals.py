"""Refusal-path contracts for task-close records."""
from pathlib import Path
import os
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_close import records


class TaskCloseRecordsRefusals(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / 'state'
        self.state.mkdir()
        self.code = 'A6-21'
        self.generation = 'a' * 32

    def valid_row(self):
        return {'task_code': self.code, 'generation': self.generation,
                'packet': 'p', 'identity': {'pid': 1, 'boot': 'b', 'created': 1},
                'host': 'sknana', 'phase': 'bound', 'branch': 'pilot/x', 'pr': None}

    def put_task(self, row):
        path = self.state / 'task-leases' / (self.code + '.json')
        records.save(path, row)

    def test_sid_refuses_invalid_values_and_accepts_canonical_code(self):
        for value in ('', '-x', 'a/b', 'a' * 129, 7, None, '../x'):
            with self.subTest(value=value), self.assertRaisesRegex(
                    ValueError, 'invalid canonical terminal task code'):
                records.sid(value)
        self.assertEqual(records.sid('A6-21'), 'A6-21')

    def test_event_and_journal_paths_refuse_invalid_ids(self):
        for event_id in ('a' * 63, 'A' * 64, 'g' * 64, None):
            with self.subTest(method='event_path', event_id=event_id), self.assertRaisesRegex(
                    ValueError, 'invalid terminal event id'):
                records.event_path(self.state, event_id)
            with self.subTest(method='journal_path', event_id=event_id), self.assertRaisesRegex(
                    ValueError, 'invalid terminal event id'):
                records.journal_path(self.state, event_id)

    def test_locked_refuses_directory_fifo_and_symlink_before_body(self):
        cases = ('directory', 'fifo', 'symlink')
        for case in cases:
            with self.subTest(kind=case):
                lock = self.state / '.claimlock.mutex'
                if case == 'directory':
                    lock.mkdir()
                elif case == 'fifo':
                    os.mkfifo(lock)
                else:
                    target = self.state / 'target'
                    target.write_text('')
                    lock.symlink_to(target)
                entered = False
                try:
                    with self.assertRaises((ValueError, OSError)):
                        with records.locked(self.state):
                            entered = True
                    self.assertFalse(entered)
                finally:
                    if lock.is_dir() and not lock.is_symlink():
                        lock.rmdir()
                    elif lock.exists() or lock.is_symlink():
                        lock.unlink()

    def test_task_refuses_missing_and_malformed_lease_rows(self):
        with self.assertRaisesRegex(ValueError, 'actual canonical task generation unavailable'):
            records.task(self.state, self.code)

        valid = self.valid_row()
        invalid_rows = (
            [],
            dict(valid, task_code='other'),
            dict(valid, generation='A' * 32),
            dict(valid, packet=7),
            dict(valid, identity=[]),
        )
        for row in invalid_rows:
            with self.subTest(row=row):
                self.put_task(row)
                with self.assertRaisesRegex(ValueError, 'actual canonical task generation unavailable'):
                    records.task(self.state, self.code)

    def test_current_rejects_stale_barrier_and_terminal_rows(self):
        self.put_task(self.valid_row())
        with self.assertRaisesRegex(ValueError, 'stale terminal task generation'):
            records.current(self.state, self.code, 'b' * 32)

        barrier = self.state / '.task-close' / 'by-task' / (self.code + '-' + self.generation + '.json')
        records.save(barrier, {'intent': True})
        with self.assertRaisesRegex(ValueError, 'terminal task intent blocks later effects'):
            records.current(self.state, self.code)
        barrier.unlink()

        for updates in ({'phase': 'closed'}, {'terminal_event': 'event'}, {'terminal': True}):
            row = dict(self.valid_row(), **updates)
            self.put_task(row)
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, 'cannot publish or resurrect'):
                records.current(self.state, self.code)

        valid = self.valid_row()
        self.put_task(valid)
        self.assertEqual(records.current(self.state, self.code), valid)

    def test_mutable_checks_holder_and_accepts_matching_context(self):
        row = self.valid_row()
        self.put_task(row)
        with self.assertRaisesRegex(ValueError, 'stale task holder context'):
            records.mutable(self.state, self.code, self.generation, {'task_code': 'other'})
        self.assertEqual(records.mutable(self.state, self.code, self.generation,
                                         records.context(row)), row)

    def test_belongs_accepts_matching_identity_and_rejects_each_mismatch(self):
        row = self.valid_row()
        row['pr'] = 42
        identity = {'task_code': self.code, 'generation': self.generation,
                    'packet_sha256': records.packet(row), 'branch': row['branch'], 'pr': 42}
        self.assertTrue(records.belongs(row, identity))
        self.assertTrue(records.belongs(dict(row, pr=None), identity))

        mismatches = (
            ('task_code', 'other'),
            ('generation', 'b' * 32),
            ('packet_sha256', '0' * 64),
            ('branch', 'pilot/other'),
            ('pr', 43),
        )
        for field, value in mismatches:
            with self.subTest(field=field):
                changed = dict(identity, **{field: value})
                self.assertFalse(records.belongs(row, changed))


if __name__ == '__main__':
    unittest.main()
