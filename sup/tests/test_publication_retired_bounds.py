"""Retirement keeps custody when persisted death evidence is untrusted."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.pr_lifecycle import publication_retired

LIMIT = 1024 * 1024
ROOT = Path(__file__).resolve().parents[2]


class PublicationRetiredBounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        producer = ROOT / 'sup/worker-heartbeat.py'
        result = subprocess.run(
            [sys.executable, '-B', str(producer)],
            capture_output=True,
            check=True,
            timeout=20,
        )
        cls.producer_snapshot = json.loads(result.stdout)
        if not isinstance(cls.producer_snapshot.get('processes'), dict):
            raise AssertionError('worker heartbeat omitted its process census')
        if cls.producer_snapshot.get('schema') != 1:
            raise AssertionError('worker heartbeat schema differs')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.record = self.state / 'publication-7.json'
        self.snapshot = self.state / 'sknana-working.json'
        self.saved = dict(pid=987654321, boot='worker-boot', created=123.0, observed=400.0)
        self.snapshot_doc = dict(self.producer_snapshot)
        self.snapshot_doc['generated'] = 500.0
        self.write_record()
        self.write_snapshot()

    def write_record(self, raw=None):
        value = json.dumps(dict(host='sknana', identity=self.saved)).encode()
        self.record.write_bytes(value if raw is None else raw)

    def write_snapshot(self, raw=None):
        value = json.dumps(self.snapshot_doc).encode()
        self.snapshot.write_bytes(value if raw is None else raw)

    def signature(self, path):
        if path.is_symlink():
            return ('symlink', os.readlink(path))
        if path.is_dir():
            return ('directory', tuple(sorted(item.name for item in path.iterdir())))
        if path.exists():
            if path.stat().st_mode & 0o170000 == 0o010000:
                return ('fifo', None)
            return ('file', path.read_bytes())
        return ('missing', None)

    def make_special_path(self, path, kind):
        if kind == 'directory':
            path.mkdir()
        else:
            os.mkfifo(path)

    def assert_retained(self):
        before = (self.signature(self.record), self.signature(self.snapshot))
        result = []
        errors = []

        def inspect():
            try:
                with patch('sup.pr_lifecycle.time.time', return_value=500.0):
                    result.append(publication_retired(self.state, 7))
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=inspect, daemon=True)
        worker.start()
        worker.join(1.5)
        self.assertFalse(worker.is_alive(), 'publication retirement blocked on evidence')
        self.assertEqual(errors, [])
        self.assertEqual(result, [False])
        after = (self.signature(self.record), self.signature(self.snapshot))
        self.assertEqual(after, before)

    def test_exact_cap_publication_record_is_accepted(self):
        raw = self.record.read_bytes()
        self.write_record(raw + b' ' * (LIMIT - len(raw)))
        with patch('sup.pr_lifecycle.time.time', return_value=500.0):
            self.assertTrue(publication_retired(self.state, 7))

    def test_oversized_publication_record_keeps_claim_custody(self):
        raw = self.record.read_bytes()
        self.write_record(raw + b' ' * (LIMIT + 1 - len(raw)))
        self.assert_retained()

    def test_exact_cap_worker_snapshot_is_accepted(self):
        raw = self.snapshot.read_bytes()
        self.write_snapshot(raw + b' ' * (LIMIT - len(raw)))
        with patch('sup.pr_lifecycle.time.time', return_value=500.0):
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
        self.assert_retained()

    def test_publication_symlink_keeps_claim_custody(self):
        target = self.state / 'record-target'
        target.write_bytes(self.record.read_bytes())
        self.record.unlink()
        self.record.symlink_to(target)
        self.assert_retained()

    def test_snapshot_symlink_keeps_claim_custody(self):
        target = self.state / 'snapshot-target'
        target.write_bytes(self.snapshot.read_bytes())
        self.snapshot.unlink()
        self.snapshot.symlink_to(target)
        self.assert_retained()

    def test_publication_directory_keeps_claim_custody(self):
        self.record.unlink()
        self.make_special_path(self.record, 'directory')
        self.assert_retained()

    def test_publication_fifo_keeps_claim_custody_without_blocking(self):
        self.record.unlink()
        self.make_special_path(self.record, 'fifo')
        self.assert_retained()

    def test_snapshot_directory_keeps_claim_custody(self):
        self.snapshot.unlink()
        self.make_special_path(self.snapshot, 'directory')
        self.assert_retained()

    def test_snapshot_fifo_keeps_claim_custody_without_blocking(self):
        self.snapshot.unlink()
        self.make_special_path(self.snapshot, 'fifo')
        self.assert_retained()

    def test_utf16_publication_record_keeps_claim_custody(self):
        record = dict(host='sknana', identity=self.saved)
        self.write_record(json.dumps(record).encode('utf-16'))
        self.assert_retained()

    def test_utf16_snapshot_keeps_claim_custody(self):
        self.write_snapshot(json.dumps(self.snapshot_doc).encode('utf-16'))
        self.assert_retained()

    def test_invalid_utf8_inside_json_strings_is_refused_and_valid_twin_works(self):
        self.saved['boot'] = 'REPLACE_ME'
        valid_record = json.dumps(dict(host='sknana', identity=self.saved)).encode()
        self.write_record(valid_record.replace(b'REPLACE_ME', b'\xff'))
        self.assert_retained()
        self.write_record(valid_record)
        with patch('sup.pr_lifecycle.time.time', return_value=500.0):
            self.assertTrue(publication_retired(self.state, 7))

        self.snapshot_doc['boot'] = 'REPLACE_ME'
        valid_snapshot = json.dumps(self.snapshot_doc).encode()
        self.write_snapshot(valid_snapshot.replace(b'REPLACE_ME', b'\xff'))
        self.assert_retained()
        self.write_snapshot(valid_snapshot)
        with patch('sup.pr_lifecycle.time.time', return_value=500.0):
            self.assertTrue(publication_retired(self.state, 7))

    def test_non_object_roots_keep_claim_custody(self):
        for raw in (b'[1]', b'null'):
            with self.subTest(record_root=raw):
                self.write_record(raw)
                self.assert_retained()
            with self.subTest(snapshot_root=raw):
                self.write_record()
                self.write_snapshot(raw)
                self.assert_retained()

    def test_deeply_nested_roots_keep_claim_custody(self):
        nested = b'[' * 100000
        self.write_record(nested)
        self.assert_retained()
        self.write_record()
        self.write_snapshot(nested)
        self.assert_retained()

    def test_sparse_retirement_records_remain_accepted(self):
        self.write_record(json.dumps(dict(host='sknana', identity=self.saved)).encode())
        with patch('sup.pr_lifecycle.time.time', return_value=500.0):
            self.assertTrue(publication_retired(self.state, 7))


if __name__ == '__main__':
    unittest.main()
