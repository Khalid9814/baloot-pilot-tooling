"""Retention metadata must be safe to read before a run can be removed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup' / 'isolate.py'
CAP = 1024 * 1024


class RetentionMetadata(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        (self.state / 'isolation-mode').write_text('shadow\n')
        self.runs = self.state / 'isolation'
        self.runs.mkdir()
        self.env = dict(os.environ, PILOT_ISOLATION_STATE=str(self.state),
                        BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1')

    def run_cli(self):
        result = subprocess.run(
            [sys.executable, '-B', str(CLI), '--', sys.executable, '-c', 'pass'],
            cwd=ROOT, env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stderr

    def run_dir(self, name):
        path = self.runs / name
        path.mkdir()
        return path

    @staticmethod
    def receipt(path, value=None):
        (path / 'receipt.json').write_text(json.dumps({'mode': 'shadow'} if value is None else value))

    def test_scalar_receipt_does_not_crash_rotation(self):
        path = self.run_dir('scalar-receipt')
        (path / 'receipt.json').write_text('[]')
        (path / 'owner.json').write_text('[]')
        self.run_cli()
        self.assertTrue(path.exists())

    def test_rejects_receipt_and_owner_symlinks(self):
        target = self.root / 'outside.json'
        target.write_text('{"mode":"shadow"}')
        receipt_link = self.run_dir('linked-receipt')
        (receipt_link / 'receipt.json').symlink_to(target)
        owner_link = self.run_dir('linked-owner')
        (owner_link / 'owner.json').symlink_to(self.root / 'dead-owner.json')
        (self.root / 'dead-owner.json').write_text(json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': 2147483647, 'created': 0}]}))
        self.run_cli()
        self.assertTrue(receipt_link.exists())
        self.assertTrue(owner_link.exists())

    def test_fifo_receipt_and_owner_are_nonblocking_and_preserved(self):
        fifo_receipt = self.run_dir('fifo-receipt')
        os.mkfifo(fifo_receipt / 'receipt.json')
        fifo_owner = self.run_dir('fifo-owner')
        os.mkfifo(fifo_owner / 'owner.json')
        self.run_cli()
        self.assertTrue(fifo_receipt.exists())
        self.assertTrue(fifo_owner.exists())

    def test_oversized_receipt_and_owner_are_preserved(self):
        receipt = self.run_dir('large-receipt')
        (receipt / 'receipt.json').write_bytes(b' ' * (CAP + 1))
        owner = self.run_dir('large-owner')
        (owner / 'receipt.json').write_text('{')
        (owner / 'owner.json').write_bytes(b' ' * (CAP + 1))
        self.run_cli()
        self.assertTrue(receipt.exists())
        self.assertTrue(owner.exists())

    def test_invalid_metadata_schemas_are_preserved(self):
        cases = {
            'scalar': ('[]', None),
            'owner-mode': ('{', {'mode': 'prove', 'processes': [{'pid': 7, 'created': 0}]}),
            'owner-empty': ('{', {'mode': 'shadow', 'processes': []}),
            'owner-pid': ('{', {'mode': 'shadow', 'processes': [{'pid': True, 'created': 0}]}),
            'owner-created': ('{', {'mode': 'shadow', 'processes': [{'pid': 7, 'created': '0'}]}),
            'owner-row': ('{', {'mode': 'shadow', 'processes': ['bad']}),
        }
        for name, (receipt, owner) in cases.items():
            path = self.run_dir(name)
            (path / 'receipt.json').write_text(receipt)
            if owner is not None:
                (path / 'owner.json').write_text(json.dumps(owner))
        self.run_cli()
        for name in cases:
            self.assertTrue((self.runs / name).exists(), name)

    def test_owner_cleanup_checks_local_process_identity(self):
        import psutil
        child = subprocess.Popen([sys.executable, '-c', 'pass'])
        child_pid = child.pid
        child.wait(timeout=10)
        stale = self.run_dir('stale-owner')
        (stale / 'owner.json').write_text(json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': child_pid, 'created': 0}]}))
        live = self.run_dir('live-owner')
        (live / 'owner.json').write_text(json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': os.getpid(),
                                               'created': psutil.Process(os.getpid()).create_time()}]}))
        self.run_cli()
        self.assertFalse(stale.exists())
        self.assertTrue(live.exists())

    def test_valid_receipts_rotate_with_current_run(self):
        for name in ('zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'):
            path = self.run_dir(name)
            self.receipt(path)
            (path / 'trace.1').write_text('trace')
        stderr = self.run_cli()
        import re
        match = re.search(r'run=(\d{8}T\d{6}Z-[0-9a-f]{12})', stderr)
        self.assertIsNotNone(match, stderr)
        # The four zz paths sort after the timestamp-prefixed current run in
        # reverse lexical order; the first pass sees only these four, while the
        # post-seal pass sees five and evicts the current run.
        self.assertEqual({p.name for p in self.runs.iterdir()},
                         {'zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'})
        self.assertFalse((self.runs / match.group(1)).exists())


if __name__ == '__main__':
    unittest.main()
