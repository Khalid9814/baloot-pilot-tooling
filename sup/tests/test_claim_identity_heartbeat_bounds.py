"""The central claim CLI must fail closed on unsafe worker snapshots."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

from sup.claim_identity import MAX_RUNTIME_JSON_BYTES

SUP = Path(__file__).resolve().parents[1]


class HeartbeatBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        claim = self.state / 'claimlock-7'
        claim.mkdir()
        (claim / 'holder').write_text('sknana 987654321\n')
        (claim / 'identity.json').write_text(json.dumps(dict(
            pid=987654321, boot='worker-boot', created=123.0,
            observed=time.time() - 700)))
        (claim / 'generation').write_text('generation\n')
        old = time.time() - 700
        os.utime(claim, (old, old))
        self.valid = json.dumps(dict(complete=True, generated=time.time(),
                                     boot='worker-boot', processes={})).encode()

    def run_claim(self, timeout=5):
        env = dict(os.environ, BALOOT_STATE=str(self.state),
                   BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        return subprocess.run(['bash', str(SUP / 'claim.sh'), 'claim', '7',
                               'khalidWorks', str(os.getpid())], env=env,
                              capture_output=True, text=True, timeout=timeout)

    def assert_retained(self, timeout=5):
        result = self.run_claim(timeout=timeout)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'claimlock-7/holder').read_text(),
                         'sknana 987654321\n')

    def assert_retired(self):
        result = self.run_claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'claimlock-7/holder').read_text(),
                         f'khalidWorks {os.getpid()}\n')

    def snapshot(self, raw=None):
        (self.state / 'sknana-working.json').write_bytes(
            self.valid if raw is None else raw)

    def test_valid_schema_less_snapshot_retires_remote_claim(self):
        self.snapshot()
        self.assert_retired()

    def test_malformed_heartbeat_cannot_retire_remote_claim(self):
        self.snapshot(b'{')
        self.assert_retained()

    def test_non_object_heartbeat_cannot_retire_remote_claim(self):
        self.snapshot(b'[]')
        self.assert_retained()

    def test_symlink_heartbeat_cannot_retire_remote_claim(self):
        target = self.state / 'snapshot-source'
        target.write_bytes(self.valid)
        (self.state / 'sknana-working.json').symlink_to(target)
        self.assert_retained()

    def test_regular_snapshot_control_retires_remote_claim(self):
        self.snapshot()
        self.assert_retired()

    def test_cap_plus_one_snapshot_cannot_retire_remote_claim(self):
        raw = self.valid + b' ' * (MAX_RUNTIME_JSON_BYTES + 1 - len(self.valid))
        self.snapshot(raw)
        self.assert_retained()

    def test_exact_cap_snapshot_can_retire_claim(self):
        raw = self.valid + b' ' * (MAX_RUNTIME_JSON_BYTES - len(self.valid))
        self.snapshot(raw)
        self.assert_retired()

    def test_empty_fifo_cannot_retire_remote_claim(self):
        path = self.state / 'sknana-working.json'
        os.mkfifo(path)
        writer = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, writer)
        self.assert_retained(timeout=2)

    def test_preloaded_fifo_cannot_retire_remote_claim(self):
        path = self.state / 'sknana-working.json'
        os.mkfifo(path)
        writer = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, writer)
        os.write(writer, self.valid)
        self.assert_retained(timeout=2)

    def test_preloaded_fifo_regular_file_control_retires_claim(self):
        self.snapshot()
        self.assert_retired()


if __name__ == '__main__':
    unittest.main()
