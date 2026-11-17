"""Focused contracts for the first task-close library slice."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from task_close import records, identity


class TaskCloseRecordsIdentity(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state = Path(temp.name) / 'state'
        self.state.mkdir()

    def test_atomic_record_round_trip_and_digest_stability(self):
        path = self.state / 'events' / 'one.json'
        row = {'z': 2, 'a': 1}
        records.save(path, row)
        self.assertEqual(records.load(path), row)
        self.assertEqual(records.digest(row), records.digest({'a': 1, 'z': 2}))

    def test_malformed_and_symlinked_records_are_refused(self):
        malformed = self.state / 'bad.json'
        malformed.write_text('{')
        with self.assertRaises(json.JSONDecodeError):
            records.load(malformed)
        target = self.state / 'target.json'
        target.write_text('{}')
        link = self.state / 'link.json'
        link.symlink_to(target)
        with self.assertRaises((ValueError, OSError)):
            records.load(link)
        with self.assertRaises(ValueError):
            records.save(link, {})
        with self.assertRaises(ValueError):
            records.member(self.state, '../escape')

    def test_event_is_content_addressed_and_refuses_changed_record(self):
        identity_row = {'task_code': 'A6-21', 'generation': 'a' * 32}
        event_id = records.digest(identity_row)
        row = {'schema': 'task-terminal-event/v1', 'id': event_id, 'identity': identity_row}
        records.save(records.event_path(self.state, event_id), row)
        self.assertEqual(records.event(self.state, event_id), row)
        changed = dict(row, schema='other')
        records.save(records.event_path(self.state, event_id), changed)
        with self.assertRaisesRegex(ValueError, 'immutable terminal event'):
            records.event(self.state, event_id)

    def test_identity_derivation_is_deterministic_and_rejects_bad_binding(self):
        packet = 'task packet'
        row = {'task_code': 'A6-21', 'generation': 'a' * 32, 'packet': packet,
               'branch': 'pilot/task', 'pr': 17}
        sha = 'b' * 40
        provider_pr = {'number': 17, 'head': {'sha': sha, 'ref': 'pilot/task'},
                       'base': {'repo': {'full_name': records.REPO}, 'ref': 'main'}}
        admitted = {'kind': 'plan-pr-agreement-v1', 'pr': 17, 'head_ref': 'pilot/task',
                    'base_ref': 'main', 'head': sha,
                    'admission': {'slice_id': 'A6-21', 'packet_sha256': hashlib.sha256(packet.encode()).hexdigest()}}
        observed = {'pr': provider_pr, 'terminal': 'merged', 'merge_sha': 'c' * 40}
        with patch.object(records, 'load', return_value=admitted):
            first = identity.identify(self.state, row, observed)
            second = identity.identify(self.state, row, observed)
        self.assertEqual(first, second)
        self.assertEqual(first['packet_sha256'], hashlib.sha256(packet.encode()).hexdigest())
        bad = dict(observed, pr=dict(provider_pr, number=18))
        with patch.object(records, 'load', return_value=admitted), self.assertRaises(ValueError):
            identity.identify(self.state, row, bad)

    def test_identity_observation_rejects_bad_pr_input(self):
        for value in (0, -1, '12', True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                identity.observe(self.state, value)


if __name__ == '__main__':
    unittest.main()
