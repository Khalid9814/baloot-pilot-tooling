"""Real CLI coverage for claim snapshot and recovery input bounds."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / 'sup' / 'claim_snapshot.py'
CAP = 32 * 1024 * 1024


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def row(raw=b'content'):
    return {'data': base64.b64encode(raw).decode(), 'sha256': checksum(raw), 'mtime_ns': 0}


def snapshot_bytes(records, pr='7'):
    return json.dumps({'pr': pr, 'records': records,
                       'sha256': checksum(json.dumps(records, sort_keys=True).encode())},
                      sort_keys=True).encode()


class ClaimSnapshotBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.snapshot = self.root / 'snapshot.json'

    def run_cli(self):
        env = os.environ.copy()
        env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1', PYTHONDONTWRITEBYTECODE='1')
        return subprocess.run([sys.executable, '-B', str(CLI), str(self.snapshot),
                               str(self.state), '7'], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=180)

    def assert_refusal(self, message):
        result = self.run_cli()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(message, result.stderr)
        return result

    def test_snapshot_byte_boundary(self):
        records = {'evidence-7.md': row(b'evidence'),
                   'evidence-7.md.identity.json': row()}
        exact = snapshot_bytes(records)
        self.snapshot.write_bytes(exact + b' ' * (CAP - len(exact)))
        self.assertEqual(self.run_cli().returncode, 0)
        self.assertEqual((self.state / 'evidence-7.md').read_bytes(), b'evidence')

        (self.state / 'evidence-7.md').write_bytes(b'protected')
        journal = self.state / '.claim-install-7.json'
        before = {p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}
        self.snapshot.write_bytes(exact + b' ' * (CAP + 1 - len(exact)))
        self.assert_refusal('claim snapshot exceeds MAX_SNAPSHOT_BYTES')
        self.assertEqual({p.name: p.read_bytes() for p in self.state.iterdir() if p.is_file()}, before)
        self.assertFalse(journal.exists())

    def test_recovery_journal_byte_boundary(self):
        records = {'evidence-7.md': row(b'evidence'),
                   'evidence-7.md.identity.json': row()}
        self.snapshot.write_bytes(snapshot_bytes(records))
        journal = self.state / '.claim-install-7.json'
        valid = json.dumps({'version': 1, 'pr': '7', 'before': {}}, sort_keys=True).encode()
        journal.write_bytes(valid + b' ' * (CAP - len(valid)))
        self.assertEqual(self.run_cli().returncode, 0)
        self.assertFalse(journal.exists())

        journal.write_bytes(valid + b' ' * (CAP + 1 - len(valid)))
        protected = self.state / 'fixcount-7'
        protected.write_bytes(b'keep')
        self.assert_refusal('claim recovery journal exceeds MAX_SNAPSHOT_BYTES')
        self.assertTrue(journal.exists())
        self.assertEqual(protected.read_bytes(), b'keep')

    def test_record_count_checked_before_row_decode(self):
        records = {'evidence-7.md': row(b'evidence'),
                   'evidence-7.md.identity.json': row()}
        records.update({f'guidance-used-7-{n}.md': row() for n in range(254)})
        self.snapshot.write_bytes(snapshot_bytes(records))
        self.assertEqual(self.run_cli().returncode, 0)
        self.assertEqual(len(records), 256)

        records['guidance-used-7-254.md'] = {'data': '!', 'sha256': '', 'mtime_ns': 0}
        self.snapshot.write_bytes(snapshot_bytes(records))
        result = self.assert_refusal('claim snapshot exceeds MAX_SNAPSHOT_RECORDS')
        self.assertNotIn('base64', result.stderr)
        self.assertFalse((self.state / 'guidance-used-7-254.md').exists())

    def test_records_must_be_object(self):
        bad = {'pr': '7', 'records': [], 'sha256': checksum(json.dumps([], sort_keys=True).encode())}
        self.snapshot.write_text(json.dumps(bad))
        result = self.assert_refusal('snapshot records must be an object')
        self.assertNotIn('AttributeError', result.stderr)

    def test_oversized_proposed_journal_is_refused_before_publication(self):
        old = b'x' * (24 * 1024 * 1024)
        (self.state / 'fixcount-7').write_bytes(old)
        records = {'evidence-7.md': row(b'evidence'),
                   'evidence-7.md.identity.json': row(), 'fixcount-7': row(b'new')}
        self.snapshot.write_bytes(snapshot_bytes(records))
        self.assert_refusal('claim recovery journal exceeds MAX_SNAPSHOT_BYTES')
        self.assertEqual((self.state / 'fixcount-7').read_bytes(), old)
        self.assertFalse((self.state / '.claim-install-7.json').exists())


if __name__ == '__main__':
    unittest.main()
