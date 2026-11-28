"""Bounded, validated persisted merge blocker observations."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import health_invariants as health


class HealthObservationBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.state = Path(self.temp.name)
        self.path = self.state/'merge-blockers.json'

    def tearDown(self):
        self.temp.cleanup()

    def write(self, raw):
        self.path.write_bytes(raw)

    def refusal(self, message):
        self.assertEqual(health.blocker_alerts(self.state, 2000),
                         {'merge-blockers': ('CRIT', 'merge blocker observation unreadable: '+message)})

    def test_empty_and_nonempty_observations(self):
        self.write(b'{}')
        self.assertEqual(health.blocker_alerts(self.state, 2000), {})
        row = {'stage': 'review', 'pr': 7, 'head': 'a'*40, 'reason_code': 'waiting',
               'dependency': 'review', 'status': 'retry', 'first_seen': 1000,
               'last_seen': 1500, 'detail': 'queued'}
        self.write(json.dumps({'review': [row]}).encode())
        self.assertEqual(health.blocker_alerts(self.state, 2000), {
            'merge-blocker-review-7': ('CRIT', 'merge review pr=7 head='+('a'*40)+
                ': waiting; dependency=review; retry; first_seen=1000; last_seen=1500; queued')})

    def test_maximum_size_observation_succeeds(self):
        self.write(b'{}'+b' '*(1048576-2))
        self.assertEqual(health.blocker_alerts(self.state, 2000), {})

    def test_oversized_stage_observation_refuses_exactly(self):
        self.write(b'{}'+b' '*(1048576-1))
        self.refusal('regular bounded repair record required: merge-blockers.json')

    def test_symlinked_stage_observation_refuses_exactly(self):
        target = self.state/'target.json'
        target.write_text('{}')
        self.path.symlink_to(target)
        self.refusal(f"[Errno 40] Too many levels of symbolic links: '{self.path}'")

    def test_nonregular_stage_observation_refuses_exactly(self):
        self.path.unlink(missing_ok=True)
        os.mkfifo(self.path)
        self.refusal('regular bounded repair record required: merge-blockers.json')

    def test_invalid_utf8_and_bom_refuse_exactly(self):
        self.write(b'\xff')
        self.refusal("'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")
        self.write(b'\xef\xbb\xbf{}')
        self.refusal('Unexpected UTF-8 BOM (decode using utf-8-sig): line 1 column 1 (char 0)')

    def test_malformed_stage_observation_refuses_exactly(self):
        self.write(b'[]')
        self.refusal('merge-blockers root must be an object')
        self.write(b'{"review":[{"stage":"other"}]}')
        self.refusal('invalid merge-blockers row')

    def test_duplicate_stage_fields_refuse_exactly(self):
        self.write(b'{"review":[],"review":[]}')
        self.refusal('duplicate merge-blockers JSON key: review')


if __name__ == '__main__':
    unittest.main()
