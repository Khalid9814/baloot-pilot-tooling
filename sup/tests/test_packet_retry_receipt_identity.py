import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
CLI = SUP / 'packet_retry.py'
ORIGINAL = b'TASK_CODE: RETRY\nEXPECTED_FILES: task.py\n'


class PacketRetryReceiptIdentity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.packet = self.root / 'packet.md'
        self.packet.write_bytes(ORIGINAL)
        self.env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0', PYTHONDONTWRITEBYTECODE='1')

    def cli(self, operation, packet=None, *args, check=True):
        result = subprocess.run([sys.executable, '-B', str(CLI), operation, str(self.state), str(packet or self.packet), *map(str, args)], capture_output=True, env=self.env)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        return result

    def envelope(self):
        baseline = self.root / 'baseline.md'
        candidate = self.root / 'candidate.md'
        baseline.write_bytes(ORIGINAL)
        candidate.write_bytes(b'TASK_CODE: RETRY\nREQUEUED: 1\nEXPECTED_FILES: task.py\n')
        output = self.cli('envelope', candidate, baseline).stdout
        self.packet.write_bytes(output)
        return output

    def write_envelope(self, raw, row):
        token = base64.b64encode(json.dumps(row, sort_keys=True).encode())
        lines = raw.splitlines(keepends=True)
        self.packet.write_bytes(lines[0] + b'PILOT_RETRY: ' + token + b'\n' + b''.join(lines[1:]))

    def forged_row(self, token):
        return {'version': 1, 'packet_sha256': hashlib.sha256(ORIGINAL).hexdigest(), 'metadata': {'REQUEUED': '1'}, 'receipt': token}

    def retain(self, token, row):
        path = self.state / 'packet-retries' / (token + '.json')
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(row, sort_keys=True))
        return path

    def test_cli_accepts_valid_retry_and_plain_packet(self):
        envelope = self.envelope()
        self.assertIn(b'REQUEUED: 1\n', self.cli('effective').stdout)
        self.assertEqual(self.cli('original').stdout, ORIGINAL)
        self.packet.write_bytes(ORIGINAL)
        self.assertEqual(self.cli('original').stdout, ORIGINAL)
        self.assertEqual(self.cli('effective').stdout, ORIGINAL)

    def test_cli_refuses_forged_receipt_identity(self):
        self.envelope()
        forged = self.forged_row('a' * 64)
        retained = self.retain(forged['receipt'], forged)
        self.write_envelope(ORIGINAL, forged)
        before = retained.read_bytes()
        for operation in ('effective', 'original', 'waits'):
            self.assertNotEqual(self.cli(operation, check=False).returncode, 0, operation)
            self.assertEqual(retained.read_bytes(), before)

    def test_cli_refuses_noncanonical_or_traversal_token(self):
        for token in ('A' * 64, 'a' * 63, 'g' * 64, '../outside'):
            with self.subTest(token=token):
                forged = self.forged_row(token)
                candidate = self.retain(token, forged)
                self.write_envelope(ORIGINAL, forged)
                for operation in ('effective', 'original', 'waits'):
                    self.assertNotEqual(self.cli(operation, check=False).returncode, 0, operation)
                if token == '../outside':
                    self.assertEqual(candidate, self.state / 'packet-retries/../outside.json')
                    self.assertTrue(candidate.exists())

    def test_cli_refuses_altered_retained_row(self):
        packet = self.envelope()
        encoded = packet.splitlines()[1].split(b': ', 1)[1]
        row = json.loads(base64.b64decode(encoded))
        path = self.retain(row['receipt'], dict(row, metadata={'REQUEUED': '2'}))
        for operation in ('effective', 'original', 'waits'):
            self.assertNotEqual(self.cli(operation, check=False).returncode, 0, operation)


if __name__ == '__main__':
    unittest.main()
