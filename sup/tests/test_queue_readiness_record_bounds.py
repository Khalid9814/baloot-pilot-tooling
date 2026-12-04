import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import task_custody
from queue_readiness import evaluate
CLI = ROOT / 'sup/queue_readiness.py'
PACKET_TEXT = 'TASK_CODE: TASK-588\nEXPECTED_FILES: src/a.py\n'


class QueueReadinessRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = self.state / 'packet.md'
        self.packet.write_text(PACKET_TEXT)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.executable(self.bin / 'gh', '#!/bin/sh\nprintf \'[]\\n\'\n')
        self.devtools = self.root / 'devtools'
        self.devtools.mkdir()
        self.executable(self.devtools / 'overlapcheck.py', "#!/bin/sh\necho 'RESULT: CLEAR fixture'\n")
        self.reserve()

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def executable(path, text):
        path.write_text(text)
        path.chmod(0o755)

    def reserve(self):
        self.lease = task_custody.reserve(
            self.state, PACKET_TEXT, 'khalidWorks', 12345,
            identity={'pid': 12345, 'boot': 'boot', 'created': 1, 'observed': 1},
        )
        self.lease_path = self.state / 'task-leases' / 'TASK-588.json'
        self.slot_path = self.state / 'task-lease-slot9.json'
        self.slot_path.write_text(json.dumps(self.lease))
        released = dict(self.lease, phase='released')
        self.lease_path.write_text(json.dumps(released))

    def write_object(self, path, raw):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)

    def lease_result(self):
        return evaluate(self.packet, self.state, {
            'packet_text': PACKET_TEXT, 'own_task_generation': None,
            'own_task_pid': None, 'open_prs': [], 'pr_states': {},
            'merged_prs': [], 'dedicated': [], 'receipt': True,
            'verifier': True, 'overlap': True,
        })

    def run_cli(self, *, slot='9', owner='12345'):
        env = {
            'PATH': str(self.bin) + os.pathsep + os.environ['PATH'],
            'HOME': str(self.root), 'PILOT_REPO': str(self.root),
            'CODEX_TASKS_DEVTOOLS': str(self.devtools), 'SLOT': slot,
            'TASK_OWNER_PID': owner, 'A1_CAP': '4', 'BALOOT_HOST': 'khalidWorks',
        }
        result = subprocess.run(
            [sys.executable, '-B', str(CLI), str(self.packet), str(self.state)],
            env=env, capture_output=True, text=True, timeout=20,
        )
        return result, json.loads(result.stdout)

    def assert_lease_refused(self, raw, message='task custody unavailable'):
        self.write_object(self.lease_path, raw)
        result = self.lease_result()
        self.assertIn(message, result['reasons'])
        self.assertFalse(result['ready'])

    def assert_slot_refused(self, raw, message):
        self.write_object(self.slot_path, raw)
        result, row = self.run_cli()
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertEqual(row, {'ready': False, 'reasons': [message]})

    @staticmethod
    def padded(raw, size):
        return raw + b' ' * (size - len(raw))

    def test_record_limit_is_1048576_literal(self):
        self.assertEqual(task_custody.RECORD_LIMIT, 1048576)

    def test_lease_exact_cap_is_accepted(self):
        raw = self.padded(json.dumps(self.lease).encode(), 1048576)
        self.write_object(self.lease_path, raw)
        self.assertNotIn('task custody unavailable', self.lease_result()['reasons'])

    def test_lease_cap_plus_one_refuses(self):
        self.assert_lease_refused(self.padded(json.dumps(self.lease).encode(), 1048577))

    def test_lease_symlink_refuses(self):
        target = self.root / 'target.json'
        target.write_text(json.dumps(self.lease))
        self.lease_path.unlink()
        self.lease_path.symlink_to(target)
        self.assertIn('task custody unavailable', self.lease_result()['reasons'])

    def test_lease_dangling_symlink_refuses(self):
        self.lease_path.unlink()
        self.lease_path.symlink_to(self.root / 'missing')
        self.assertIn('task custody unavailable', self.lease_result()['reasons'])

    def test_lease_directory_refuses(self):
        self.lease_path.unlink()
        self.lease_path.mkdir()
        self.assertIn('task custody unavailable', self.lease_result()['reasons'])

    def test_lease_fifo_refuses_without_blocking(self):
        self.lease_path.unlink()
        os.mkfifo(self.lease_path)
        outcome = []
        worker = threading.Thread(target=lambda: outcome.append(self.lease_result()), daemon=True)
        worker.start()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        self.assertIn('task custody unavailable', outcome[0]['reasons'])

    def test_lease_invalid_utf8_refuses(self):
        raw = json.dumps({'value': 'PLACEHOLDER'}).encode().replace(b'PLACEHOLDER', b'\xff')
        self.assert_lease_refused(raw)

    def test_lease_malformed_json_refuses(self):
        self.assert_lease_refused(b'{')

    def test_lease_valid_utf8_twin_is_accepted(self):
        self.write_object(self.lease_path, json.dumps({'value': 'valid'}).encode())
        self.assertNotIn('task custody unavailable', self.lease_result()['reasons'])

    def test_lease_utf16_refuses(self):
        self.assert_lease_refused(json.dumps(self.lease).encode('utf-16'))

    def test_lease_nonobject_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                self.assert_lease_refused(raw)

    def test_lease_nested_json_refuses_cleanly(self):
        nested = b'{"x":' + b'{"x":' * 100000 + b'0' + b'}' * 100000 + b'}'
        self.assert_lease_refused(nested)

    def test_lease_100000_depth_refuses_cleanly(self):
        self.assert_lease_refused(b'{"x":' + b'[' * 100000 + b'0' + b']' * 100000 + b'}')

    def test_absent_lease_remains_optional(self):
        self.lease_path.unlink()
        reasons = self.lease_result()['reasons']
        self.assertNotIn('task custody unavailable', reasons)
        self.assertNotIn('task already has custody or bound PR', reasons)

    def test_matching_own_lease_is_not_blocked(self):
        self.lease_path.write_text(json.dumps(self.lease))
        result = evaluate(self.packet, self.state, {
            'packet_text': PACKET_TEXT, 'own_task_generation': self.lease['generation'],
            'own_task_pid': 12345, 'open_prs': [], 'pr_states': {}, 'merged_prs': [],
            'dedicated': [], 'receipt': True, 'verifier': True, 'overlap': True,
        })
        self.assertNotIn('task already has custody or bound PR', result['reasons'])

    def test_lease_fields_use_decoded_record(self):
        self.lease_path.write_text(json.dumps(self.lease))
        result = self.lease_result()
        self.assertIn('task already has custody or bound PR', result['reasons'])

    def test_slot_exact_cap_is_accepted(self):
        self.write_object(self.slot_path, self.padded(json.dumps(self.lease).encode(), 1048576))
        result, _ = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)

    def test_slot_cap_plus_one_refuses(self):
        raw = self.padded(json.dumps(self.lease).encode(), 1048577)
        self.assert_slot_refused(raw, 'regular bounded repair record required: task-lease-slot9.json')

    def test_slot_symlink_refuses_instead_of_becoming_absent(self):
        target = self.root / 'slot-target.json'
        target.write_text(json.dumps(self.lease))
        self.slot_path.unlink()
        self.slot_path.symlink_to(target)
        result, row = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(row['reasons'], ['regular bounded repair record required: task-lease-slot9.json'])

    def test_slot_dangling_symlink_refuses(self):
        self.slot_path.unlink()
        self.slot_path.symlink_to(self.root / 'missing-slot')
        result, row = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(row['reasons'], ['regular bounded repair record required: task-lease-slot9.json'])

    def test_slot_directory_refuses(self):
        self.slot_path.unlink()
        self.slot_path.mkdir()
        result, row = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(row['reasons'], ['regular bounded repair record required: task-lease-slot9.json'])

    def test_slot_fifo_refuses_without_blocking(self):
        self.slot_path.unlink()
        os.mkfifo(self.slot_path)
        outcome = []
        worker = threading.Thread(target=lambda: outcome.append(self.run_cli()), daemon=True)
        worker.start()
        worker.join(10)
        self.assertFalse(worker.is_alive())
        result, row = outcome[0]
        self.assertEqual(result.returncode, 2)
        self.assertEqual(row['reasons'], ['regular bounded repair record required: task-lease-slot9.json'])

    def test_slot_invalid_utf8_refuses(self):
        raw = json.dumps({'value': 'PLACEHOLDER'}).encode().replace(b'PLACEHOLDER', b'\xff')
        self.assert_slot_refused(raw, "'utf-8' codec can't decode byte 0xff in position 11: invalid start byte")

    def test_slot_malformed_json_refuses(self):
        self.assert_slot_refused(
            b'{',
            'Expecting property name enclosed in double quotes: line 1 column 2 (char 1)',
        )

    def test_slot_valid_utf8_twin_is_accepted(self):
        self.write_object(self.slot_path, json.dumps({'value': 'valid'}).encode())
        result, _ = self.run_cli()
        self.assertNotEqual(result.returncode, 2)

    def test_slot_utf16_refuses(self):
        self.assert_slot_refused(
            json.dumps(self.lease).encode('utf-16'),
            "'utf-8' codec can't decode byte 0xff in position 0: invalid start byte",
        )

    def test_slot_nonobject_roots_refuse(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(raw=raw):
                self.assert_slot_refused(raw, 'invalid task custody record')

    def test_slot_nested_json_refuses_cleanly(self):
        nested = b'{"x":' + b'{"x":' * 100000 + b'0' + b'}' * 100000 + b'}'
        self.assert_slot_refused(nested, 'invalid task custody record')

    def test_slot_100000_depth_refuses_cleanly(self):
        self.assert_slot_refused(b'{"x":' + b'[' * 100000 + b'0' + b']' * 100000 + b'}', 'invalid task custody record')

    def test_absent_slot_remains_no_own_identity(self):
        self.slot_path.unlink()
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('invalid task custody record', row['reasons'])

    def test_slot_matching_owner_sets_generation(self):
        self.lease_path.write_text(json.dumps(self.lease))
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('task already has custody or bound PR', row['reasons'])

    def test_slot_fields_use_decoded_record(self):
        self.lease_path.write_text(json.dumps(self.lease))
        result, row = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('task already has custody or bound PR', row['reasons'])

    def test_slot_pid_mismatch_leaves_generation_none(self):
        row = dict(self.lease, identity=dict(self.lease['identity'], pid=999))
        self.slot_path.write_text(json.dumps(row))
        self.lease_path.write_text(json.dumps(self.lease))
        result, observed = self.run_cli()
        self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('task already has custody or bound PR', observed['reasons'])

    def test_slot_invalid_file_is_ignored_without_decimal_gates(self):
        self.slot_path.write_text('{')
        for slot, owner in (('', '12345'), ('x', '12345'), ('9', ''), ('9', 'x')):
            with self.subTest(slot=slot, owner=owner):
                result, row = self.run_cli(slot=slot, owner=owner)
                self.assertNotEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn('invalid task custody record', row['reasons'])
