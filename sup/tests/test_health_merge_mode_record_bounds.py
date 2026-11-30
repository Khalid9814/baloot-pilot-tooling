"""Bounded installed-plan reads in health observation."""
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
import health_parts.merge_mode as merge_mode
from repair_lifecycle import records


class HealthMergeModeRecordBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.plan = self.root / 'plan.json'

    def write_plan(self, raw):
        self.plan.write_bytes(raw)
        return merge_mode.plan_state(self.plan, self.state)

    def padded_plan(self, size):
        raw = json.dumps({'slices': [], 'execution_policy': {}}).encode()
        return raw + b' ' * (size - len(raw))

    def test_exact_cap_is_accepted(self):
        self.assertEqual(len(self.padded_plan(4194304)), 4194304)
        self.assertEqual(self.write_plan(self.padded_plan(4194304)), 'installed')

    def test_cap_plus_one_refuses(self):
        self.assertEqual(len(self.padded_plan(4194305)), 4194305)
        self.plan.write_bytes(self.padded_plan(4194305))
        with self.assertRaises(ValueError) as raised:
            records.read(self.plan, 4194304)
        self.assertEqual(str(raised.exception), 'regular bounded repair record required: plan.json')
        self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')

    def test_growth_race_refuses(self):
        self.plan.write_bytes(b'{}')
        with patch.object(records.os, 'read', return_value=b'abc'):
            with self.assertRaises(ValueError) as raised:
                records.read(self.plan, 2)
        self.assertEqual(str(raised.exception), 'repair record exceeds byte limit')

    def test_metadata_race_refuses(self):
        self.plan.write_bytes(b'{}')
        real_fstat = os.fstat
        calls = 0

        def changing_fstat(fd):
            nonlocal calls
            calls += 1
            result = real_fstat(fd)
            if calls == 1:
                return result
            values = list(result)
            values[8] += 1
            return os.stat_result(values)

        with patch.object(records.os, 'fstat', side_effect=changing_fstat):
            with self.assertRaises(ValueError) as raised:
                records.read(self.plan, 4194304)
        self.assertEqual(str(raised.exception), 'repair record changed during read')

    def test_symlink_refuses(self):
        target = self.root / 'target.json'
        target.write_text('{}')
        self.plan.symlink_to(target)
        with patch.object(merge_mode, 'read') as bounded_read:
            self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')
        bounded_read.assert_not_called()

    def test_dangling_symlink_refuses(self):
        self.plan.symlink_to(self.root / 'absent')
        with patch.object(merge_mode, 'read') as bounded_read:
            self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')
        bounded_read.assert_not_called()

    def test_directory_refuses(self):
        self.plan.mkdir()
        with patch.object(merge_mode, 'read') as bounded_read:
            self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')
        bounded_read.assert_not_called()

    def test_fifo_refuses_without_blocking(self):
        os.mkfifo(self.plan)
        result = []
        with patch.object(merge_mode, 'read') as bounded_read:
            worker = threading.Thread(target=lambda: result.append(
                merge_mode.plan_state(self.plan, self.state)), daemon=True)
            worker.start()
            worker.join(1)
        bounded_read.assert_not_called()
        self.assertFalse(worker.is_alive())
        self.assertEqual(result, ['unavailable'])

    def test_invalid_utf8_refuses(self):
        valid = json.dumps({'slices': [], 'execution_policy': {}, 'value': 'x'}).encode()
        self.assertEqual(self.write_plan(valid.replace(b'"x"', b'"\xff"')), 'unavailable')

    def test_valid_utf8_twin_is_accepted(self):
        raw = json.dumps(
            {'slices': [], 'execution_policy': {}, 'value': 'é'}, ensure_ascii=False
        ).encode('utf-8')
        self.assertEqual(self.write_plan(raw), 'installed')

    def test_utf16_refuses(self):
        raw = json.dumps({'slices': [], 'execution_policy': {}}).encode('utf-16')
        self.assertEqual(self.write_plan(raw), 'unavailable')

    def test_nonobject_roots_refuse(self):
        for raw in (b'[]', b'null'):
            with self.subTest(raw=raw):
                self.assertEqual(self.write_plan(raw), 'unavailable')

    def test_100000_depth_refuses_cleanly(self):
        self.write_plan(b'[' * 100000 + b'0' + b']' * 100000)
        self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')

    def test_absent_record_behavior_is_preserved(self):
        self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'missing')
        (self.state / 'enforcement-plan-installed').touch()
        self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'lost')

    def test_caller_policy_validation_remains(self):
        self.assertEqual(self.write_plan(b'{"slices":[]}'), 'unavailable')
        with patch.object(merge_mode, 'read', return_value=None):
            self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')

    def test_schema_conditions_are_checked_separately(self):
        cases = (
            {'slices': {}, 'execution_policy': {}},
            {'slices': 'x', 'execution_policy': {}},
            {'slices': None, 'execution_policy': {}},
            {'slices': [], 'execution_policy': []},
            {'slices': [], 'execution_policy': 'x'},
            {'slices': [], 'execution_policy': None},
        )
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.write_plan(json.dumps(case).encode()), 'unavailable')

    def test_race_refusals_map_to_unavailable(self):
        for message in (
            'repair record exceeds byte limit',
            'repair record changed during read',
        ):
            with self.subTest(message=message):
                self.plan.write_bytes(b'{}')
                with patch.object(merge_mode, 'read', side_effect=ValueError(message)):
                    self.assertEqual(
                        merge_mode.plan_state(self.plan, self.state), 'unavailable'
                    )

    def test_read_oserror_maps_to_unavailable(self):
        self.plan.write_bytes(b'{}')
        with patch.object(merge_mode, 'read', side_effect=OSError('read failed')):
            self.assertEqual(merge_mode.plan_state(self.plan, self.state), 'unavailable')


if __name__ == '__main__':
    unittest.main()
