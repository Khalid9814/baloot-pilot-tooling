"""Retention metadata must be safe to read before a run can be removed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import stat
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup' / 'isolate.py'
CAP = 1024 * 1024
from sup.isolate_parts import retention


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
        target_before = target.read_bytes()
        for name in ('zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'):
            candidate = self.run_dir(name)
            self.receipt(candidate)
        receipt_link = self.run_dir('linked-receipt')
        (receipt_link / 'receipt.json').symlink_to(target)
        self.run_cli()
        self.assertTrue(receipt_link.exists())
        self.assertEqual(target.read_bytes(), target_before)

    def test_rejects_owner_symlink(self):
        owner_link = self.run_dir('linked-owner')
        (owner_link / 'owner.json').symlink_to(self.root / 'dead-owner.json')
        (self.root / 'dead-owner.json').write_text(json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': 2147483647, 'created': 0}]}))
        self.run_cli()
        self.assertTrue(owner_link.exists())

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO is unavailable')
    def test_fifo_receipt_and_owner_are_nonblocking_and_preserved(self):
        fifo_receipt = self.run_dir('fifo-receipt')
        os.mkfifo(fifo_receipt / 'receipt.json')
        for name in ('zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'):
            candidate = self.run_dir(name)
            self.receipt(candidate)
        fifo_owner = self.run_dir('fifo-owner')
        os.mkfifo(fifo_owner / 'owner.json')
        import json
        receipt_fd = os.open(fifo_receipt / 'receipt.json', os.O_RDWR | os.O_NONBLOCK)
        owner_fd = os.open(fifo_owner / 'owner.json', os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, receipt_fd)
        self.addCleanup(os.close, owner_fd)
        os.write(receipt_fd, b'{"mode":"shadow"}')
        os.write(owner_fd, json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': 2147483647, 'created': 0}]}).encode())
        self.run_cli()
        self.assertTrue(fifo_receipt.exists())
        self.assertTrue(fifo_owner.exists())

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO is unavailable')
    def test_no_writer_fifo_receipt_refuses_without_blocking_in_subprocess(self):
        fifo_run = self.run_dir('no-writer-fifo')
        os.mkfifo(fifo_run / 'receipt.json')
        self.run_cli()
        self.assertTrue((fifo_run / 'receipt.json').exists())

    def test_oversized_receipt_and_owner_are_preserved(self):
        for name in ('zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'):
            candidate = self.run_dir(name)
            self.receipt(candidate)
        receipt = self.run_dir('large-receipt')
        receipt_raw = json.dumps({'mode': 'shadow', 'pad': 'x' * CAP}).encode()
        self.assertGreater(len(receipt_raw), CAP)
        (receipt / 'receipt.json').write_bytes(receipt_raw)
        owner = self.run_dir('large-owner')
        (owner / 'receipt.json').write_text('{')
        owner_raw = json.dumps({'mode': 'shadow', 'processes': [
            {'pid': 2147483647, 'created': 0}], 'pad': 'x' * CAP}).encode()
        self.assertGreater(len(owner_raw), CAP)
        (owner / 'owner.json').write_bytes(owner_raw)
        self.run_cli()
        self.assertTrue(receipt.exists())
        self.assertTrue(owner.exists())

    def test_value_error_and_recursion_error_are_unavailable_per_run(self):
        malformed = {
            'a-value-error': '{',
            'b-recursion-error': '[' * 10000 + ']' * 10000,
        }
        for name in sorted(malformed):
            path = self.run_dir(name)
            (path / 'receipt.json').write_text(malformed[name])
        stale = self.run_dir('z-stale-owner')
        (stale / 'owner.json').write_text(json.dumps(
            {'mode': 'shadow', 'processes': [{'pid': 2147483647, 'created': 0}]}))
        self.run_cli()
        for name in malformed:
            self.assertTrue((self.runs / name).exists(), name)
        self.assertFalse(stale.exists())

    def test_metadata_reader_checks_reported_size_before_read(self):
        reads = []
        parsed = []
        path = self.run_dir('fixture')
        (path / 'receipt.json').write_text('{"mode":"shadow"}')
        real_fstat = os.fstat

        class FakeOS:
            O_RDONLY = os.O_RDONLY
            O_NOFOLLOW = os.O_NOFOLLOW
            O_NONBLOCK = os.O_NONBLOCK
            O_DIRECTORY = os.O_DIRECTORY

            @staticmethod
            def open(*args):
                return os.open(*args)

            @staticmethod
            def fstat(fd):
                info = real_fstat(fd)
                return type('Info', (), {'st_mode': info.st_mode,
                                         'st_size': CAP + 1})()

            @staticmethod
            def read(_fd, size):
                reads.append(size)
                return b'{"mode":"shadow"}'

            @staticmethod
            def close(fd):
                os.close(fd)

        class FakeJSON:
            @staticmethod
            def loads(raw):
                parsed.append(raw)
                return json.loads(raw)

        import fcntl
        import shutil
        context = {'os': FakeOS, 'stat': stat, 'json': FakeJSON,
                   'fcntl': fcntl, 'shutil': shutil}
        retention.rotate_shadow(context, self.runs, 4, CAP * 2)
        self.assertEqual(reads, [])
        self.assertEqual(parsed, [])

    def test_metadata_reader_caps_read_at_cap_plus_one_and_rejects_that_length(self):
        reads = []
        parsed = []
        path = self.run_dir('fixture')
        (path / 'receipt.json').write_text('{"mode":"shadow"}')
        valid_prefix = b'{"mode":"shadow"}'
        payload = valid_prefix + b' ' * (CAP + 2 - len(valid_prefix))
        real_fstat = os.fstat

        class FakeOS:
            O_RDONLY = os.O_RDONLY
            O_NOFOLLOW = os.O_NOFOLLOW
            O_NONBLOCK = os.O_NONBLOCK
            O_DIRECTORY = os.O_DIRECTORY

            @staticmethod
            def open(*args):
                return os.open(*args)

            @staticmethod
            def fstat(fd):
                info = real_fstat(fd)
                return type('Info', (), {'st_mode': info.st_mode, 'st_size': 0})()

            @staticmethod
            def read(_fd, size):
                reads.append(size)
                return payload[:size]

            @staticmethod
            def close(fd):
                os.close(fd)

        class FakeJSON:
            @staticmethod
            def loads(raw):
                parsed.append(raw)
                return json.loads(raw)

        import fcntl
        import shutil
        context = {'os': FakeOS, 'stat': stat, 'json': FakeJSON,
                   'fcntl': fcntl, 'shutil': shutil}
        retention.rotate_shadow(context, self.runs, 4, CAP * 2)
        self.assertEqual(reads, [CAP + 1])
        self.assertEqual(parsed, [])

    def test_invalid_metadata_schemas_are_preserved(self):
        cases = {
            'scalar': ('[]', None),
            'owner-mode': ('{', {'mode': 'prove', 'processes': [{'pid': 7, 'created': 0}]}),
            'owner-empty': ('{', {'mode': 'shadow', 'processes': []}),
            'owner-pid': ('{', {'mode': 'shadow', 'processes': [{'pid': True, 'created': 0}]}),
            'owner-created': ('{', {'mode': 'shadow', 'processes': [{'pid': 7, 'created': '0'}]}),
            'owner-created-bool': ('{', {'mode': 'shadow', 'processes': [{'pid': 7, 'created': True}]}),
            'owner-row': ('{', {'mode': 'shadow', 'processes': ['bad']}),
            'receipt-mode': ('{"mode":"prove"}', None),
        }
        for name, (receipt, owner) in cases.items():
            path = self.run_dir(name)
            (path / 'receipt.json').write_text(receipt)
            if owner is not None:
                (path / 'owner.json').write_text(json.dumps(owner))
        self.run_cli()
        for name in cases:
            self.assertTrue((self.runs / name).exists(), name)

    def test_non_shadow_receipt_survives_rotation_pressure(self):
        for name in ('zz-shadow-03', 'zz-shadow-02', 'zz-shadow-01', 'zz-shadow-00'):
            path = self.run_dir(name)
            self.receipt(path)
        candidate = self.run_dir('zz-receipt-mode')
        self.receipt(candidate, {'mode': 'prove'})

        self.run_cli()

        self.assertTrue(candidate.exists())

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
