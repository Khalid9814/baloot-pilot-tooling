"""Exercise receipt path custody through the production command line."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.packet_receipt import encode


class ReceiptPathCustody(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = self.root / 'packet.md'
        self.text = 'TASK_CODE: T\nEXPECTED_FILES: ["docs/a.md"]\n'
        self.packet.write_text(self.text)
        self.packet_hash = hashlib.sha256(self.packet.read_bytes()).hexdigest()
        self.receipt = encode(self.packet_hash, self.text, '2026-11-12T00:00:00Z',
                              reason='Recorded supervisor acceptance for this fixture')
        self.packet_ok = self.state / 'packet-ok'
        self.packet_ok.mkdir()

    def install_receipt(self, directory=None):
        target = (directory or self.packet_ok) / self.packet_hash
        target.write_bytes(self.receipt)
        return target

    def run_cli(self, timeout=5):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        return subprocess.run(
            [sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'packet_receipt.py'),
             'check', str(self.state), self.packet_hash, str(self.packet)],
            text=True, capture_output=True, env=env, timeout=timeout)

    def assert_refused(self, result):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('packet receipt refused:', result.stderr)

    def assert_reason(self, result, reason):
        self.assert_refused(result)
        self.assertEqual(result.stderr, 'packet receipt refused: ' + reason + '\n')

    def test_cli_accepts_valid_receipt_through_symlinked_state_root(self):
        self.install_receipt()
        alias = self.root / 'state-alias'
        alias.symlink_to(self.state)
        self.state = alias
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_refuses_symlinked_packet_ok_directory(self):
        outside = self.root / 'outside'
        outside.mkdir()
        self.install_receipt(outside)
        self.packet_ok.rmdir()
        try:
            self.packet_ok.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'symlinks unavailable: {error}')
        self.assert_reason(self.run_cli(), 'receipt missing or symlinked')

    def test_cli_refuses_symlinked_receipt_leaf(self):
        outside = self.root / 'outside-receipt'
        outside.write_bytes(self.receipt)
        try:
            (self.packet_ok / self.packet_hash).symlink_to(outside)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'symlinks unavailable: {error}')
        self.assert_reason(self.run_cli(), 'receipt missing or symlinked')

    def test_cli_reports_missing_receipt_with_stable_reason(self):
        self.assert_reason(self.run_cli(), 'receipt missing or symlinked')

    def test_cli_reports_missing_packet_ok_with_stable_reason(self):
        self.packet_ok.rmdir()
        self.assert_reason(self.run_cli(), 'receipt missing or symlinked')

    def fifo_fixture(self):
        path = self.packet_ok / self.packet_hash
        try:
            os.mkfifo(path)
            writer = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'FIFO unavailable: {error}')
        self.addCleanup(os.close, writer)
        os.write(writer, self.receipt)

    def test_cli_refuses_complete_receipt_fifo(self):
        self.fifo_fixture()
        self.assert_reason(self.run_cli(timeout=10), 'receipt is not a regular file')

    def test_cli_fifo_open_is_nonblocking(self):
        try:
            os.mkfifo(self.packet_ok / self.packet_hash)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f'FIFO unavailable: {error}')
        try:
            result = self.run_cli(timeout=10)
        except subprocess.TimeoutExpired:
            self.fail('receipt CLI blocked while opening a FIFO')
        self.assert_reason(result, 'receipt is not a regular file')

    def test_cli_refuses_json_receipt_that_fails_validate(self):
        wrong_hash = 'f' * 64
        if wrong_hash == self.packet_hash:
            wrong_hash = 'e' * 64
        raw = encode(wrong_hash, self.text, '2026-11-12T00:00:00Z',
                     reason='Recorded supervisor acceptance for this fixture')
        (self.packet_ok / self.packet_hash).write_bytes(raw)
        self.assert_refused(self.run_cli())


if __name__ == '__main__':
    unittest.main()
