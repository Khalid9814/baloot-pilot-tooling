"""Retirement keeps custody when persisted death evidence is untrusted."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.pr_lifecycle import publication_retired

LIMIT = 1024 * 1024


class PublicationRetiredBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.record = self.state / 'publication-7.json'
        self.snapshot = self.state / 'sknana-working.json'
        now = time.time()
        self.saved = dict(pid=987654321, boot='worker-boot', created=123.0,
                          observed=now - 100)
        self.snapshot_doc = dict(complete=True, generated=now, boot='worker-boot',
                                 processes={})
        self.write_record()
        self.write_snapshot()

    def write_record(self, raw=None):
        value = json.dumps(dict(host='sknana', identity=self.saved)).encode()
        self.record.write_bytes(value if raw is None else raw)

    def write_snapshot(self, raw=None):
        value = json.dumps(self.snapshot_doc).encode()
        self.snapshot.write_bytes(value if raw is None else raw)

    def assert_retained(self):
        before = (self.record.read_bytes(), self.snapshot.read_bytes())
        self.assertFalse(publication_retired(self.state, 7))
        self.assertEqual((self.record.read_bytes(), self.snapshot.read_bytes()), before)

    def test_exact_cap_publication_record_is_accepted(self):
        raw = self.record.read_bytes()
        self.write_record(raw + b' ' * (LIMIT - len(raw)))
        self.assertTrue(publication_retired(self.state, 7))

    def test_oversized_publication_record_keeps_claim_custody(self):
        raw = self.record.read_bytes()
        self.write_record(raw + b' ' * (LIMIT + 1 - len(raw)))
        self.assert_retained()

    def test_exact_cap_worker_snapshot_is_accepted(self):
        raw = self.snapshot.read_bytes()
        self.write_snapshot(raw + b' ' * (LIMIT - len(raw)))
        self.assertTrue(publication_retired(self.state, 7))

    def test_oversized_worker_snapshot_keeps_claim_custody(self):
        raw = self.snapshot.read_bytes()
        self.write_snapshot(raw + b' ' * (LIMIT + 1 - len(raw)))
        self.assert_retained()

    def test_missing_publication_record_retains_existing_retirement_result(self):
        self.record.unlink()
        self.assertTrue(publication_retired(self.state, 7))

    def test_missing_worker_snapshot_keeps_claim_custody(self):
        self.snapshot.unlink()
        self.assertFalse(publication_retired(self.state, 7))

    def test_symlink_evidence_keeps_claim_custody(self):
        target = self.state / 'target'
        target.write_bytes(self.record.read_bytes())
        self.record.unlink()
        self.record.symlink_to(target)
        self.assertFalse(publication_retired(self.state, 7))

    def test_utf16_retirement_evidence_keeps_claim_custody(self):
        self.write_record(json.dumps(dict(host='sknana', identity=self.saved)).encode('utf-16'))
        self.assert_retained()

    def test_sparse_retirement_records_remain_accepted(self):
        self.write_record(json.dumps(dict(host='sknana', identity={
            'pid': self.saved['pid'], 'boot': self.saved['boot'],
            'created': self.saved['created'], 'observed': self.saved['observed']})).encode())
        self.assertTrue(publication_retired(self.state, 7))


if __name__ == '__main__':
    unittest.main()
