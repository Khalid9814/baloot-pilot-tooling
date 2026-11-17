"""UTC timestamps on owner Telegram audit records."""
import json
import time
import unittest

from sup.tests import test_owner_telegram as fixture


class OwnerAuditTime(unittest.TestCase):
    def setUp(self):
        self.case = fixture.Telegram()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)

    def rows(self):
        path = self.case.state/'owner-telegram.audit.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def test_audit_timestamp_is_utc_and_near_current_time(self):
        before = time.time()
        self.case.bridge.audit('timestamp-check', detail='kept')
        after = time.time()
        row = self.rows()[-1]
        self.assertRegex(row['ts'], r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
        # Parse the explicit Z as UTC for the comparison.
        import calendar
        stamp = calendar.timegm(time.strptime(row['ts'], '%Y-%m-%dT%H:%M:%SZ'))
        self.assertGreaterEqual(stamp, before - 2)
        self.assertLessEqual(stamp, after + 2)

    def test_caller_cannot_supply_timestamp_and_no_row_is_written(self):
        with self.assertRaisesRegex(ValueError, '^audit ts is reserved$'):
            self.case.bridge.audit('reserved-check', ts='caller-value')
        self.assertEqual(self.rows(), [])

    def test_existing_fields_are_preserved(self):
        self.case.bridge.audit('preserved-check', pr=1726, reason='fixture')
        row = self.rows()[-1]
        self.assertEqual({key: value for key, value in row.items() if key != 'ts'},
                         dict(event='preserved-check', pr=1726, reason='fixture'))
        self.assertEqual(set(row), {'event', 'ts', 'pr', 'reason'})
