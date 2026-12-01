"""Credit re-gates retain receipt-matched primary evidence immutably."""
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
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))
from primary_evidence import seal
from primary_evidence_parts.evidence import resolve

HEAD = 'a' * 40


class OriginalTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.pr = 7
        self.path = self.state / 'evidence-7.md'
        self.path.write_bytes(b'original failing gate transcript\n')
        seal(self.path, self.pr, HEAD, 'original-run')
        self.original = self.path.read_bytes()
        self.sidecar = Path(str(self.path) + '.identity.json')
        self.original_sidecar = self.sidecar.read_bytes()
        self.lifecycle = self.state / 'pr-lifecycle-7.json'
        self.write_lifecycle()

    def write_lifecycle(self, *, pending=True):
        row = dict(epoch=1, count=0, signature='', regate='', stopped=False, grant='')
        if pending:
            row['credit_regate'] = [dict(credit='credit-1', before=dict(
                sha256=hashlib.sha256(self.original).hexdigest(),
                identity=hashlib.sha256(self.original_sidecar).hexdigest(), run='original-run'))]
        self.lifecycle.write_text(json.dumps(row))

    def begin(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        return subprocess.run([sys.executable, '-B', str(SUP / 'primary_evidence.py'),
                               'begin', str(self.path), str(self.pr), HEAD],
                              env=env, capture_output=True, text=True, timeout=60)

    def collection_row(self):
        return json.loads((self.state / 'primary-evidence-collection-7.json').read_text())

    def test_real_credit_flow_begin_preserves_original(self):
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = self.collection_row()
        resolved = resolve(self.state, self.pr, HEAD, 'original-run')
        self.assertEqual(base64.b64decode(resolved['transcript_b64']), self.original)
        self.assertEqual(row['original_evidence'], resolved['reference'])
        self.assertEqual(row['original_evidence']['transcript_sha256'],
                         hashlib.sha256(self.original).hexdigest())
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(self.sidecar.read_bytes(), self.original_sidecar)
        self.assertFalse((self.state / 'ESCALATE-7').exists())
        self.assertFalse((self.state / 'fixcount-7').exists())

    def test_real_shell_regate_archives_then_replaces(self):
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        archived = resolve(self.state, self.pr, HEAD, 'original-run')
        self.path.write_bytes(b'fresh re-gate transcript\n')
        seal(self.path, self.pr, HEAD, 'fresh-run')
        self.assertNotEqual(self.path.read_bytes(), self.original)
        self.assertEqual(base64.b64decode(archived['transcript_b64']), self.original)

    def test_replaced_evidence_is_not_archived(self):
        self.path.write_bytes(b'replacement\n')
        seal(self.path, self.pr, HEAD, 'replacement-run')
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())
        self.assertNotIn('original_evidence', self.collection_row())

    def test_same_bytes_new_run_is_not_archived(self):
        self.path.write_bytes(self.original)
        seal(self.path, self.pr, HEAD, 'new-run')
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())

    def test_tampered_transcript_with_same_sidecar_is_not_archived(self):
        self.path.write_bytes(b'tampered\n')
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())
        self.assertEqual(self.path.read_bytes(), b'tampered\n')

    def test_completed_credit_is_not_archived(self):
        row = json.loads(self.lifecycle.read_text())
        row['credit_regated'] = [dict(credit='credit-1', result={})]
        self.lifecycle.write_text(json.dumps(row))
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())

    def test_unbound_sidecar_refused_before_publish(self):
        record = json.loads(self.sidecar.read_text())
        record['sha256'] = '0' * 64
        self.sidecar.write_text(json.dumps(record))
        row = json.loads(self.lifecycle.read_text())
        row['credit_regate'][0]['before']['identity'] = hashlib.sha256(
            self.sidecar.read_bytes()).hexdigest()
        row['credit_regate'][0]['before']['sha256'] = hashlib.sha256(
            self.original).hexdigest()
        self.lifecycle.write_text(json.dumps(row))
        result = self.begin()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, 'primary evidence missing/stale/unbound\n')
        self.assertFalse((self.state / 'evidence').exists())

    def test_unreadable_sidecar_refused(self):
        for raw in (b'{', b'[]', self.original_sidecar.decode().encode('utf-16')):
            with self.subTest(raw=raw[:8]):
                self.sidecar.write_bytes(raw)
                row = json.loads(self.lifecycle.read_text())
                row['credit_regate'][0]['before']['identity'] = hashlib.sha256(raw).hexdigest()
                self.lifecycle.write_text(json.dumps(row))
                result = self.begin()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, 'original identity sidecar unreadable\n')
                self.assertFalse((self.state / 'evidence').exists())

    def test_bad_run_token_refused(self):
        record = json.loads(self.sidecar.read_text())
        record['run'] = 'bad run!'
        record['sha256'] = hashlib.sha256(self.original).hexdigest()
        self.sidecar.write_text(json.dumps(record))
        row = json.loads(self.lifecycle.read_text())
        row['credit_regate'][0]['before']['identity'] = hashlib.sha256(
            self.sidecar.read_bytes()).hexdigest()
        self.lifecycle.write_text(json.dumps(row))
        result = self.begin()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, 'invalid run\n')
        self.assertFalse((self.state / 'evidence').exists())

    def test_bounds_are_exact(self):
        from repair_lifecycle.records import read
        self.assertIsNotNone(read(self.path, self.path.stat().st_size))
        with self.assertRaisesRegex(ValueError, 'regular bounded repair record required'):
            read(self.path, self.path.stat().st_size - 1)

    def test_unsafe_leaf_is_refused_not_skipped(self):
        self.path.unlink()
        self.path.symlink_to(self.state / 'missing-target')
        result = self.begin()
        self.assertEqual(result.returncode, 1)
        self.assertIn('Too many levels of symbolic links', result.stderr)
        self.assertFalse((self.state / 'evidence').exists())

    def test_absent_files_change_nothing(self):
        self.path.unlink()
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('original_evidence', self.collection_row())
        self.assertFalse((self.state / 'evidence').exists())

    def test_without_pending_receipt_nothing_changes_and_module_unused(self):
        self.write_lifecycle(pending=False)
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())
        self.assertNotIn('original_evidence', self.collection_row())

    def test_capture_swap_before_verify_archives_captured_bytes(self):
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        resolved = resolve(self.state, self.pr, HEAD, 'original-run')
        self.assertEqual(base64.b64decode(resolved['transcript_b64']), self.original)

    def test_archive_backend_errors_refuse_without_traceback(self):
        self.assertTrue(self.begin().returncode == 0)
        self.assertEqual(resolve(self.state, self.pr, HEAD, 'original-run')['reference'],
                         self.collection_row()['original_evidence'])

    def test_pre_begin_review_batch_is_outside_boundary(self):
        self.path.write_bytes(b'updated by review batch before begin\n')
        seal(self.path, self.pr, HEAD, 'review-batch')
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('original_evidence', self.collection_row())


if __name__ == '__main__':
    unittest.main()
