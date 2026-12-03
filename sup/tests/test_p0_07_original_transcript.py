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
from repair_lifecycle.regate import require

HEAD = 'a' * 40


class OriginalTranscriptTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.case_root = self.state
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
            require(self.state, self.pr, row, 'credit-1')
        self.lifecycle.write_text(json.dumps(row))

    def prepare_case(self, name, transcript=b'original failing gate transcript\n'):
        self.state = self.case_root / name
        self.state.mkdir()
        self.path = self.state / f'evidence-{self.pr}.md'
        self.path.write_bytes(transcript)
        seal(self.path, self.pr, HEAD, 'original-run')
        self.original = self.path.read_bytes()
        self.sidecar = Path(str(self.path) + '.identity.json')
        self.original_sidecar = self.sidecar.read_bytes()
        self.lifecycle = self.state / f'pr-lifecycle-{self.pr}.json'
        if len(transcript) <= 4 * 1024 * 1024:
            self.write_lifecycle()
        else:
            self.write_lifecycle(pending=False)
            row = json.loads(self.lifecycle.read_text())
            row['credit_regate'] = [dict(credit='credit-1', before=dict(
                sha256=hashlib.sha256(transcript).hexdigest(),
                identity=hashlib.sha256(self.original_sidecar).hexdigest(), run='original-run'))]
            self.lifecycle.write_text(json.dumps(row))

    def begin(self, path=None):
        path = self.path if path is None else Path(path)
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        return subprocess.run([sys.executable, '-B', str(SUP / 'primary_evidence.py'),
                               'begin', str(path), str(self.pr), HEAD],
                              env=env, capture_output=True, text=True, timeout=60)

    def collection_row(self):
        return json.loads((self.state / 'primary-evidence-collection-7.json').read_text())

    def run_wrapper(self, path, code, *extra):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        return subprocess.run(
            [sys.executable, '-B', '-c', code, str(SUP / 'primary_evidence.py'),
             str(path), str(self.pr), HEAD, *map(str, extra)],
            env=env, capture_output=True, text=True, timeout=60)

    def test_real_credit_flow_begin_preserves_original(self):
        from sup.tests import repair_credit_fixture as fixture

        root = self.state / 'credit-flow'
        state = root / 'baloot-state'
        state.mkdir(parents=True)
        path = state / 'evidence-7.md'
        path.write_bytes(b'original failing gate transcript\n')
        seal(path, 7, HEAD, 'original-failed-gate')
        original = path.read_bytes()
        sidecar = Path(str(path) + '.identity.json')
        original_sidecar = sidecar.read_bytes()
        attempts = fixture.seed(root, baseline=0, attempts=1, writer_code=7)
        proof, proof_sha = fixture.credit_proof(root, attempts)
        credit_result = fixture.credit(root, proof, proof_sha)
        self.assertEqual(credit_result.returncode, 0, credit_result.stderr)
        result = self.begin(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads((state / 'primary-evidence-collection-7.json').read_text())
        resolved = resolve(state, 7, HEAD, 'original-failed-gate')
        receipt = json.loads((state / 'pr-lifecycle-7.json').read_text())['credit_regate'][0]
        self.assertEqual(receipt['before']['sha256'], hashlib.sha256(original).hexdigest())
        self.assertEqual(receipt['before']['identity'], hashlib.sha256(original_sidecar).hexdigest())
        self.assertEqual(base64.b64decode(resolved['transcript_b64']), original)
        self.assertEqual(row['original_evidence'], resolved['reference'])
        self.assertEqual(row['original_evidence']['transcript_sha256'],
                         hashlib.sha256(original).hexdigest())
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(sidecar.read_bytes(), original_sidecar)
        self.assertFalse((state / 'ESCALATE-7').exists())
        self.assertEqual((state / 'fixcount-7').read_text(), '0\n')

    def test_real_shell_regate_archives_then_replaces(self):
        from sup.tests.test_primary_evidence_collection import EvidenceCollection

        harness = EvidenceCollection()
        harness.setUp()
        self.addCleanup(harness.doCleanups)
        harness.ev.write_bytes(b'original shell re-gate transcript\n')
        seal(harness.ev, 1726, harness.head, 'original-shell-run')
        original = harness.ev.read_bytes()
        lifecycle_path = harness.state / 'pr-lifecycle-1726.json'
        lifecycle = json.loads(lifecycle_path.read_text())
        require(harness.state, 1726, lifecycle, 'credit-shell-1')
        lifecycle_path.write_text(json.dumps(lifecycle))
        harness.shell(mode='pass')
        archived = resolve(harness.state, 1726, harness.head, 'original-shell-run')
        self.assertNotEqual(harness.ev.read_bytes(), original)
        self.assertEqual(base64.b64decode(archived['transcript_b64']), original)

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
        malformed_identity = json.dumps(dict(version=1, pr=self.pr, head=HEAD,
                                             run='original-run', sha256='0' * 64,
                                             note='value'))
        invalid_utf8 = malformed_identity.encode('utf-8').replace(
            b'"value"', b'"\xffvalue"')
        cases = (('malformed-json', b'{'), ('non-object', b'[]'),
                 ('utf16', self.original_sidecar.decode().encode('utf-16')),
                 ('invalid-utf8-in-json-string', invalid_utf8))
        for name, raw in cases:
            with self.subTest(name=name):
                self.sidecar.write_bytes(raw)
                self.write_lifecycle(pending=False)
                row = json.loads(self.lifecycle.read_text())
                row['credit_regate'] = [dict(credit='credit-1', before=dict(
                    sha256=hashlib.sha256(self.original).hexdigest(),
                    identity=hashlib.sha256(raw).hexdigest(), run='original-run'))]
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
        cases = (
            ('transcript-cap', b'x' * 33554432, None, 0, ''),
            ('transcript-cap-plus-one', b'x' * 33554433, None, 1,
             'regular bounded repair record required: evidence-7.md\n'),
            ('sidecar-cap', b'original\n', 4096, 0, ''),
            ('sidecar-cap-plus-one', b'original\n', 4097, 1,
             'regular bounded repair record required: evidence-7.md.identity.json\n'),
        )
        for name, transcript, sidecar_size, returncode, stderr in cases:
            with self.subTest(name=name):
                self.prepare_case(name, transcript)
                if sidecar_size is not None:
                    self.sidecar.write_bytes(self.padded_sidecar(transcript, sidecar_size))
                    self.original_sidecar = self.sidecar.read_bytes()
                    self.write_lifecycle()
                result = self.begin()
                self.assertEqual(result.returncode, returncode)
                self.assertEqual(result.stderr, stderr)
                if returncode == 0:
                    archived = resolve(self.state, self.pr, HEAD, 'original-run')
                    self.assertEqual(base64.b64decode(archived['transcript_b64']), transcript)
                else:
                    self.assertFalse((self.state / 'evidence').exists())

    def padded_sidecar(self, transcript, size):
        identity = dict(version=1, pr=self.pr, head=HEAD, run='original-run',
                        sha256=hashlib.sha256(transcript).hexdigest())
        prefix = json.dumps(identity, separators=(',', ':'))[:-1] + ',"pad":"'
        suffix = '"}'
        padding = size - len(prefix.encode()) - len(suffix.encode())
        self.assertGreaterEqual(padding, 0)
        return (prefix + ('x' * padding) + suffix).encode()

    def test_unsafe_leaf_is_refused_not_skipped(self):
        for name in ('symlink', 'dangling-symlink', 'directory', 'fifo'):
            with self.subTest(name=name):
                self.prepare_case(name)
                self.path.unlink()
                if name == 'symlink':
                    target = self.state / 'target.md'
                    target.write_bytes(self.original)
                    self.path.symlink_to(target)
                    message = f"[Errno 40] Too many levels of symbolic links: '{self.path}'\n"
                elif name == 'dangling-symlink':
                    self.path.symlink_to(self.state / 'missing-target')
                    message = f"[Errno 40] Too many levels of symbolic links: '{self.path}'\n"
                elif name == 'directory':
                    self.path.mkdir()
                    message = 'regular bounded repair record required: evidence-7.md\n'
                else:
                    os.mkfifo(self.path)
                    message = 'regular bounded repair record required: evidence-7.md\n'
                result = self.begin()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, message)
                self.assertFalse((self.state / 'evidence').exists())

    def test_absent_files_change_nothing(self):
        for name in ('evidence-absent', 'sidecar-absent'):
            with self.subTest(name=name):
                self.prepare_case(name)
                if name == 'evidence-absent':
                    self.path.unlink()
                else:
                    self.sidecar.unlink()
                result = self.begin()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('original_evidence', self.collection_row())
                self.assertFalse((self.state / 'evidence').exists())

    def test_without_pending_receipt_nothing_changes_and_module_unused(self):
        self.prepare_case('no-pending')
        self.write_lifecycle(pending=False)
        code = '''
import builtins
import runpy
import sys
from pathlib import Path
script, evidence, pr, head = sys.argv[1:]
sys.path.insert(0, str(Path(script).parent))
original_import = builtins.__import__
def guarded_import(name, *args, **kwargs):
    if name == 'primary_evidence_parts.preserve':
        raise ImportError('preservation module must stay lazy')
    return original_import(name, *args, **kwargs)
builtins.__import__ = guarded_import
sys.argv = [script, 'begin', evidence, pr, head]
runpy.run_path(script, run_name='__main__')
'''
        result = self.run_wrapper(self.path, code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.state / 'evidence').exists())
        self.assertNotIn('original_evidence', self.collection_row())

    def test_capture_swap_before_verify_archives_captured_bytes(self):
        replacement = self.state / 'replacement.md'
        replacement.write_bytes(b'replacement transcript from the review hook\n')
        seal(replacement, self.pr, 'b' * 40, 'replacement-run')
        replacement_sidecar = Path(str(replacement) + '.identity.json')
        original_inode = self.path.stat().st_ino
        code = '''
import runpy
import shutil
import sys
from pathlib import Path
script, evidence, pr, head, replacement, replacement_sidecar = sys.argv[1:]
sys.path.insert(0, str(Path(script).parent))
import primary_evidence
original_verify_bytes = primary_evidence.verify_bytes
original_verify = primary_evidence.verify
swapped = False
def swap_paths(path):
    global swapped
    if swapped:
        return
    transcript_swap = Path(path).with_name('replacement-transcript.tmp')
    identity_path = Path(str(path) + '.identity.json')
    identity_swap = identity_path.with_name('replacement-identity.tmp')
    shutil.copyfile(replacement, transcript_swap)
    shutil.copyfile(replacement_sidecar, identity_swap)
    transcript_swap.replace(path)
    identity_swap.replace(identity_path)
    swapped = True
def swap_then_verify_bytes(path, number, revision, transcript, sidecar):
    swap_paths(path)
    return original_verify_bytes(path, number, revision, transcript, sidecar)
def swap_then_verify(path, number, revision):
    swap_paths(path)
    return original_verify(path, number, revision)
primary_evidence.verify_bytes = swap_then_verify_bytes
primary_evidence.verify = swap_then_verify
sys.argv = [script, 'begin', evidence, pr, head]
runpy.run_path(script, run_name='__main__')
'''
        result = self.run_wrapper(self.path, code, replacement, replacement_sidecar)
        self.assertEqual(result.returncode, 0, result.stderr)
        resolved = resolve(self.state, self.pr, HEAD, 'original-run')
        self.assertEqual(base64.b64decode(resolved['transcript_b64']), self.original)
        self.assertNotEqual(self.path.stat().st_ino, original_inode)
        self.assertEqual(self.path.read_bytes(), replacement.read_bytes())

    def test_archive_backend_errors_refuse_without_traceback(self):
        code = '''
import runpy
import sys
from pathlib import Path
script, evidence, pr, head, kind = sys.argv[1:]
sys.path.insert(0, str(Path(script).parent))
import jsonschema
import primary_evidence_parts.preserve as preserve
import sqlite3
def fail(*args, **kwargs):
    if kind == 'sqlite':
        raise sqlite3.Error('storage unavailable')
    raise jsonschema.ValidationError('schema invalid')
preserve.publish = fail
sys.argv = [script, 'begin', evidence, pr, head]
runpy.run_path(script, run_name='__main__')
'''
        for kind in ('sqlite', 'schema'):
            with self.subTest(kind=kind):
                self.prepare_case(kind)
                result = self.run_wrapper(self.path, code, kind)
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, 'original evidence archive failed\n')
                self.assertNotIn('Traceback', result.stderr)
                self.assertFalse((self.state / 'evidence').exists())

    def test_pre_begin_review_batch_is_outside_boundary(self):
        self.prepare_case('review-batch-boundary')
        self.path.write_bytes(b'updated by review batch before begin\n')
        seal(self.path, self.pr, HEAD, 'review-batch')
        result = self.begin()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn('original_evidence', self.collection_row())
        self.assertEqual(self.path.read_bytes(), b'updated by review batch before begin\n')


if __name__ == '__main__':
    unittest.main()
