import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import enforce_plan
from repair_lifecycle import records


CAP = 4194304
VALID = dict(slices=[], execution_policy={})


class PlanRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = self.root / 'plan.json'
        self.state = self.root / 'state'

    def write_valid(self, size=None):
        data = json.dumps(VALID).encode('utf-8')
        if size is not None:
            data += b' ' * (size - len(data))
        self.plan.write_bytes(data)

    def refused(self, message):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(ValueError) as caught:
                enforce_plan.load(self.plan, self.state)
        self.assertEqual(str(caught.exception), message)
        self.assertEqual(stderr.getvalue(), 'plan unavailable; merge refused: ' + message + '\n')
        alert = json.loads((self.state / 'enforcement-plan-alert.json').read_text())
        self.assertEqual(alert['reason'], 'plan unavailable: ' + message)

    def test_exact_cap_is_accepted(self):
        self.write_valid(CAP)
        self.assertEqual(self.plan.stat().st_size, 4194304)
        self.assertEqual(enforce_plan.load(self.plan, self.state), VALID)

    def test_cap_plus_one_refuses(self):
        self.write_valid(CAP + 1)
        self.assertEqual(self.plan.stat().st_size, 4194305)
        self.refused('regular bounded repair record required: plan.json')

    def test_growth_race_refuses(self):
        self.write_valid()
        original = os.read
        grown = False

        def growing_read(fd, size):
            nonlocal grown
            data = original(fd, size)
            if data and not grown:
                grown = True
                with open(self.plan, 'ab') as output:
                    output.write(b' ' * (CAP + 1))
            return data

        with patch.object(records.os, 'read', side_effect=growing_read):
            self.refused('repair record exceeds byte limit')

    def test_disappears_after_existence_check_refuses(self):
        self.write_valid()
        stderr = io.StringIO()
        with patch.object(enforce_plan, 'read', return_value=None):
            with contextlib.redirect_stderr(stderr):
                with self.assertRaises(FileNotFoundError) as caught:
                    enforce_plan.load(self.plan, self.state)
        self.assertEqual(str(caught.exception), str(self.plan))
        self.assertEqual(stderr.getvalue(), 'plan unavailable; merge refused: ' + str(self.plan) + '\n')
        alert = json.loads((self.state / 'enforcement-plan-alert.json').read_text())
        self.assertEqual(alert['reason'], 'plan unavailable: ' + str(self.plan))

    def test_metadata_race_refuses(self):
        self.write_valid()
        original = records.os.fstat
        calls = 0

        def changing_fstat(fd):
            nonlocal calls
            result = original(fd)
            calls += 1
            if calls == 2:
                fields = (
                    result.st_mode,
                    result.st_ino,
                    result.st_dev,
                    result.st_nlink,
                    result.st_uid,
                    result.st_gid,
                    result.st_size + 1,
                    result.st_atime,
                    result.st_mtime,
                    result.st_ctime,
                )
                return os.stat_result(fields)
            return result

        with patch.object(records.os, 'fstat', side_effect=changing_fstat):
            self.refused('repair record changed during read')

    def test_symlink_refuses(self):
        target = self.root / 'target'
        target.write_text(json.dumps(VALID))
        self.plan.symlink_to(target)
        self.refused('plan is symlinked')

    def test_dangling_symlink_refuses(self):
        self.plan.symlink_to(self.root / 'missing')
        self.refused('plan is symlinked')

    def test_directory_refuses(self):
        self.plan.mkdir()
        self.refused('regular bounded repair record required: plan.json')

    def test_fifo_refuses_without_blocking(self):
        os.mkfifo(self.plan)
        result = []

        def load_plan():
            try:
                enforce_plan.load(self.plan, self.state)
            except Exception as error:
                result.append(error)

        worker = threading.Thread(target=load_plan, daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(result), 1)
        self.assertIsInstance(result[0], ValueError)
        self.assertEqual(str(result[0]), 'regular bounded repair record required: plan.json')

    def test_invalid_utf8_refuses(self):
        data = json.dumps(dict(slices=[], execution_policy={}, note='PLACEHOLDER'))
        encoded = data.encode('utf-8')
        self.plan.write_bytes(encoded.replace(b'PLACEHOLDER', b'\xff'))
        self.refused("'utf-8' codec can't decode byte 0xff in position 48: invalid start byte")

    def test_valid_utf8_twin_is_accepted(self):
        payload = dict(slices=[], execution_policy={}, note='café')
        self.plan.write_text(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(enforce_plan.load(self.plan, self.state)['note'], 'café')

    def test_utf16_refuses(self):
        self.plan.write_bytes(json.dumps(VALID).encode('utf-16'))
        self.refused("'utf-8' codec can't decode byte 0xff in position 0: invalid start byte")

    def test_nonobject_roots_refuse(self):
        for value in ('[]', 'null'):
            with self.subTest(value=value):
                self.plan.write_text(value)
                self.refused('invalid installed plan')

    def test_2000_depth_is_accepted_without_recursion_error(self):
        nested = '[' * 2000 + '0' + ']' * 2000
        self.plan.write_text('{"slices": [], "execution_policy": {}, "extra": ' + nested + '}')
        loaded = enforce_plan.load(self.plan, self.state)
        self.assertEqual(loaded['slices'], [])
        self.assertEqual(loaded['execution_policy'], {})
        self.assertEqual(len(loaded['extra']), 1)

    def test_100000_depth_refuses_cleanly(self):
        self.plan.write_text('[' * 100000 + '0' + ']' * 100000)
        stderr = io.StringIO()
        message = 'maximum recursion depth exceeded while decoding a JSON array from a unicode string'
        with contextlib.redirect_stderr(stderr):
            with self.assertRaises(RecursionError) as caught:
                enforce_plan.load(self.plan, self.state)
        self.assertEqual(str(caught.exception), message)
        self.assertEqual(stderr.getvalue(), 'plan unavailable; merge refused: ' + message + '\n')
        alert = json.loads((self.state / 'enforcement-plan-alert.json').read_text())
        self.assertEqual(alert['reason'], 'plan unavailable: ' + message)

    def test_absent_record_behavior_is_preserved(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertIsNone(enforce_plan.load(self.plan, self.state))
        reason = ('UNINSTALLED_PLAN: plan admission, freeze and ruleset execution unavailable; '
                  'independent merge gates remain enforced')
        self.assertEqual(stderr.getvalue(), reason + ': ' + str(self.plan) + '\n')
        alert = json.loads((self.state / 'enforcement-plan-alert.json').read_text())
        self.assertEqual(alert, {'severity': 'WARN', 'reason': reason})

    def test_caller_policy_validation_remains(self):
        self.plan.write_text(json.dumps(dict(slices='invalid', execution_policy={})))
        self.refused('invalid installed plan')

    def test_non_dict_execution_policy_refused(self):
        self.plan.write_text(json.dumps(dict(slices=[], execution_policy='invalid')))
        self.refused('invalid installed plan')


if __name__ == '__main__':
    unittest.main()
