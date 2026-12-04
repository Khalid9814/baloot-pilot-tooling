"""Bounded startup marker reads preserve recovery health outcomes."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from sup import health_invariants as health


CRIT = ('CRIT', 'recovery not yet observed; startup marker missing or unreadable; '
        'local enforcement checks continue')
WARN = ('WARN', 'recovery not yet observed; local enforcement checks continue')
RECOVERY = ('CRIT', 'recovery not yet observed; local enforcement checks continue')
LIMIT_SUBMITTED = 64
LIMIT_LANDED = 4 * 1024 * 1024


class RecoveryRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.now = 10000.0
        self.env = patch.dict(os.environ, {}, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        os.environ.pop('AP3_LANDED_GENERATION', None)
        os.environ.pop('AP3_DEPLOYMENT', None)
        self.submitted = self.state / 'health-recovery-submitted.json'

    def landed_path(self):
        generation = 'a' * 64
        deployment = self.state / 'deployment'
        (deployment / 'receipts').mkdir(parents=True, exist_ok=True)
        os.environ['AP3_LANDED_GENERATION'] = generation
        os.environ['AP3_DEPLOYMENT'] = str(deployment)
        return deployment / 'receipts' / (generation + '.json')

    def call(self):
        return health.recovery_unobserved(self.state, self.now)

    def write(self, path, value):
        path.write_bytes(json.dumps(value, separators=(',', ':')).encode())

    def test_valid_timestamps_on_each_side_of_grace_for_both_marker_kinds(self):
        for landed in (False, True):
            path = self.landed_path() if landed else self.submitted
            field = 'landed_at' if landed else 'submitted_at'
            for age, expected in ((299, WARN), (300, RECOVERY)):
                self.write(path, {field: self.now-age})
                with self.subTest(landed=landed, age=age):
                    self.assertEqual(self.call(), expected)

    def test_submitted_marker_at_byte_limit_is_accepted(self):
        prefix = b'{"submitted_at":9999}'
        self.submitted.write_bytes(prefix + b' ' * (LIMIT_SUBMITTED-len(prefix)))
        self.assertEqual(self.call(), WARN)

    def test_submitted_marker_limit_plus_one_returns_exact_critical_tuple(self):
        prefix = b'{"submitted_at":9999}'
        self.submitted.write_bytes(prefix + b' ' * (LIMIT_SUBMITTED+1-len(prefix)))
        self.assertEqual(self.call(), CRIT)

    def test_landed_receipt_extra_properties_are_accepted(self):
        path = self.landed_path()
        value = {'landed_at': self.now-1, 'manifest': {'extra': True},
                 'padding': 'x' * (320 * 1024)}
        self.write(path, value)
        before = path.read_bytes()
        self.assertEqual(self.call(), WARN)
        self.assertEqual(path.read_bytes(), before)
        self.assertNotIn('manifest', vars(health))

    def test_landed_receipt_at_byte_limit_is_accepted(self):
        path = self.landed_path()
        prefix = b'{"landed_at":9999,"padding":"'
        suffix = b'"}'
        path.write_bytes(prefix + b'x' * (LIMIT_LANDED-len(prefix)-len(suffix)) + suffix)
        self.assertEqual(self.call(), WARN)

    def test_landed_receipt_limit_plus_one_returns_exact_critical_tuple(self):
        path = self.landed_path()
        prefix = b'{"landed_at":9999,"padding":"'
        suffix = b'"}'
        path.write_bytes(prefix + b'x' * (LIMIT_LANDED+1-len(prefix)-len(suffix)) + suffix)
        self.assertEqual(self.call(), CRIT)

    def test_missing_marker_returns_exact_critical_tuple(self):
        self.assertEqual(self.call(), CRIT)

    def test_symlinked_marker_returns_exact_critical_tuple(self):
        target = self.state / 'target'
        self.write(target, {'submitted_at': self.now-1})
        self.submitted.symlink_to(target)
        self.assertEqual(self.call(), CRIT)

    def test_dangling_symlink_returns_exact_critical_tuple(self):
        self.submitted.symlink_to(self.state / 'absent')
        self.assertEqual(self.call(), CRIT)

    def test_nonregular_marker_with_valid_content_returns_exact_critical_tuple(self):
        os.mkfifo(self.submitted)
        keeper = os.open(self.submitted, os.O_RDONLY | os.O_NONBLOCK)
        self.addCleanup(os.close, keeper)
        writer = os.open(self.submitted, os.O_WRONLY | os.O_NONBLOCK)
        os.write(writer, json.dumps({'submitted_at': self.now-1}, separators=(',', ':')).encode())
        os.close(writer)
        results = []
        thread = threading.Thread(target=lambda: results.append(self.call()), daemon=True)
        thread.start()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(results, [CRIT])

    def test_malformed_marker_returns_exact_critical_tuple(self):
        self.submitted.write_bytes(b'{')
        self.assertEqual(self.call(), CRIT)

    def utf8_marker(self, replacement):
        value = {'submitted_at': self.now-1, 'note': 'PLACEHOLDER'}
        raw = json.dumps(value, separators=(',', ':')).encode()
        self.submitted.write_bytes(raw.replace(b'PLACEHOLDER', replacement))

    def test_invalid_utf8_in_string_value_returns_exact_critical_tuple(self):
        self.utf8_marker(b'\xff')
        self.assertEqual(self.call(), CRIT)

    def test_same_receipt_with_valid_utf8_is_accepted(self):
        self.utf8_marker('caf\u00e9'.encode())
        self.assertEqual(self.call(), WARN)

    def test_scalar_root_returns_exact_critical_tuple(self):
        self.submitted.write_text('[]')
        self.assertEqual(self.call(), CRIT)

    def test_missing_timestamp_returns_exact_critical_tuple(self):
        self.write(self.submitted, {'other': 1})
        self.assertEqual(self.call(), CRIT)

    def test_wrong_timestamp_type_returns_exact_critical_tuple(self):
        self.write(self.submitted, {'submitted_at': '9999'})
        self.assertEqual(self.call(), CRIT)

    def test_invalid_timestamp_returns_exact_critical_tuple(self):
        for timestamp in (float('nan'), float('inf'), 0, self.now+1):
            with self.subTest(timestamp=timestamp):
                self.write(self.submitted, {'submitted_at': timestamp})
                self.assertEqual(self.call(), CRIT)

    def test_duplicate_marker_fields_return_exact_critical_tuple(self):
        self.submitted.write_text('{"submitted_at":9999,"submitted_at":9998}')
        self.assertEqual(self.call(), CRIT)

    def test_concurrent_in_place_modification_returns_exact_critical_tuple(self):
        self.write(self.submitted, {'submitted_at': self.now-1})
        from sup.repair_lifecycle import records
        original = os.read
        changed = []

        def mutate(fd, size):
            if not changed:
                changed.append(True)
                with open(self.submitted, 'ab') as writable:
                    writable.write(b' ')
            return original(fd, size)

        with patch.object(records.os, 'read', side_effect=mutate):
            with self.assertRaisesRegex(ValueError, 'repair record changed during read'):
                records.read(self.submitted, LIMIT_SUBMITTED)
        self.assertEqual(len(changed), 1)
        changed.clear()
        self.write(self.submitted, {'submitted_at': self.now-1})
        with patch.object(records.os, 'read', side_effect=mutate):
            self.assertEqual(self.call(), CRIT)


if __name__ == '__main__':
    unittest.main()
