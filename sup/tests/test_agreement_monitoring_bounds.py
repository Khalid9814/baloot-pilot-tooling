import sys
from pathlib import Path
SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

import errno
import json
import os
import tempfile
import unittest
from unittest.mock import patch

import agreement_producer as ap
import repair_lifecycle.records as records


class AgreementMonitoringBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.wait = self.state / 'agreement-wait.json'
        self.alert = self.state / 'agreement-producer-alert.json'

    def write(self, path, value):
        path.write_text(json.dumps(value))

    def wait_row(self, since=0, stage='AGREEMENT'):
        return {'waits': {'S1': {'slice_id': 'S1', 'since': since, 'stage': stage}}}

    def test_nofollow_symlinks_warn_and_remain_unchanged(self):
        for path in (self.wait, self.alert):
            with self.subTest(path=path.name):
                target = self.state / (path.name + '.target')
                target.write_text(json.dumps(self.wait_row(0) if path == self.wait else {'reason': 'target'}))
                path.symlink_to(target)
                before = target.read_bytes()
                try:
                    self.assertEqual(ap.wait_alerts(self.state, 2000),
                                     {'agreement-producer': ('WARN', 'agreement telemetry unreadable: ValueError')})
                    if path == self.wait:
                        with self.assertRaises(ValueError) as caught:
                            ap.observe_wait(self.state, {}, 1)
                        self.assertEqual(str(caught.exception),
                                         'agreement telemetry symlink refused: agreement-wait.json')
                    self.assertEqual(target.read_bytes(), before)
                finally:
                    path.unlink(missing_ok=True)

    def test_fifo_and_oversize_are_refused_at_all_read_sites(self):
        for path in (self.wait, self.alert):
            with self.subTest(kind='fifo', path=path.name):
                os.mkfifo(path)
                try:
                    result = ap.wait_alerts(self.state, 2000)
                    self.assertEqual(result['agreement-producer'], ('WARN', 'agreement telemetry unreadable: ValueError'))
                    with self.assertRaisesRegex(ValueError, 'regular bounded repair record required'):
                        records.read(path, 65536)
                finally:
                    path.unlink(missing_ok=True)
        huge_wait = {'waits': {}, 'padding': 'x' * 66000}
        huge_alert = {'reason': 'x' * 66000}
        for path, value, observer in ((self.wait, huge_wait, True),
                                      (self.wait, huge_wait, False),
                                      (self.alert, huge_alert, False)):
            with self.subTest(kind='oversize', path=path.name, observer=observer):
                self.write(path, value)
                if observer:
                    with self.assertRaisesRegex(ValueError, 'regular bounded repair record required: agreement-wait.json'):
                        ap.observe_wait(self.state, {}, 1)
                else:
                    self.assertEqual(ap.wait_alerts(self.state, 2000)['agreement-producer'],
                                     ('WARN', 'agreement telemetry unreadable: ValueError'))

    def test_size_growth_race_is_refused(self):
        self.write(self.alert, {'reason': 'small'})
        real_read, real_os_read = records.read, os.read
        appended = False
        def grow(fd, count):
            nonlocal appended
            chunk = real_os_read(fd, count)
            if not appended:
                appended = True
                with self.alert.open('ab') as stream:
                    stream.write(b' ' * 66000)
            return chunk
        with patch('repair_lifecycle.records.os.read', side_effect=grow):
            with self.assertRaisesRegex(ValueError, 'repair record exceeds byte limit'):
                real_read(self.alert, 65536)
        self.write(self.alert, {'reason': 'small'})
        appended = False
        with patch('repair_lifecycle.records.os.read', side_effect=grow):
            self.assertEqual(ap.wait_alerts(self.state, 1)['agreement-producer'],
                             ('WARN', 'agreement telemetry unreadable: ValueError'))

    def test_each_public_read_uses_captured_snapshot(self):
        real_read = records.read
        cases = (
            ('observe previous wait', self.wait, self.wait_row(10),
             lambda: ap.observe_wait(self.state, {'ready_blockers': [{'slice_id': 'S1', 'request': 'AGREEMENT'}]}, 20),
             {'version': 2, 'waits': {'S1': {'slice_id': 'S1', 'stage': 'AGREEMENT', 'request': 'AGREEMENT', 'since': 10, 'observed': 20, 'details': ''}}}),
            ('wait inventory', self.wait, self.wait_row(0), lambda: ap.wait_alerts(self.state, 2000),
             ('agreement-wait', ('WARN', 'S1 pending AGREEMENT >30 min'))),
            ('producer alert', self.alert, {'reason': 'captured'}, lambda: ap.wait_alerts(self.state, 2000),
             ('agreement-producer', ('WARN', 'captured'))),
        )
        for label, path, original, invoke, expected in cases:
            with self.subTest(read=label):
                self.write(path, original)
                def capture_then_replace(candidate, limit, *, missing=None):
                    raw = real_read(candidate, limit, missing=missing)
                    if candidate == path:
                        replacement = self.state / (path.name + '.new')
                        replacement.write_text(json.dumps(self.wait_row(1000, 'REPLACED') if path == self.wait else {'reason': 'replacement'}))
                        os.replace(replacement, path)
                    return raw
                with patch('repair_lifecycle.records.read', side_effect=capture_then_replace):
                    result = invoke()
                if label == 'observe previous wait': self.assertEqual(json.loads(path.read_text()), expected)
                else: self.assertEqual(result[expected[0]], expected[1])

    def test_json_recursion_is_normalized_at_both_public_entries(self):
        deep = '[' * 20000 + ']' * 20000
        self.wait.write_text(deep)
        self.assertEqual(ap.wait_alerts(self.state, 1)['agreement-producer'],
                         ('WARN', 'agreement telemetry unreadable: ValueError'))
        with self.assertRaisesRegex(ValueError, '^agreement telemetry JSON nesting exceeds limit$'):
            ap.observe_wait(self.state, {}, 1)

    def test_missing_empty_and_malformed_records_keep_existing_behavior(self):
        self.assertEqual(ap.wait_alerts(self.state, 1), {})
        self.wait.write_text('{"waits":{}}')
        ap.observe_wait(self.state, {}, 1)
        self.write(self.alert, {'reason': 'retained'})
        self.wait.write_text('not json')
        self.assertEqual(ap.wait_alerts(self.state, 1)['agreement-producer'],
                         ('WARN', 'agreement telemetry unreadable: JSONDecodeError'))
        self.assertEqual(json.loads(self.alert.read_text())['reason'], 'retained')


if __name__ == '__main__':
    unittest.main()
