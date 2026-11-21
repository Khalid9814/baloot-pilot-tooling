"""Bounded, no-follow capture at the gate recorder CLI boundary."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sup.tests.gate_manifest_fixture import write as write_manifest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'sup/record-gate-pass.py'
HEAD = 'a' * 40
LIMIT = 16 * 1024 * 1024
MANIFEST_LIMIT = 1024 * 1024
MESSAGE = 'bounded gate log capture refused'
MANIFEST_MESSAGE = 'bounded gate manifest capture refused'


class RecorderInputBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.log = self.root / 'gate.log'
        self.env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                        PYTHONDONTWRITEBYTECODE='1')

    def invoke(self, log=None, manifest=None, exit_code=0, attempt=False):
        log = Path(log or self.log)
        args = [sys.executable, '-B', str(SCRIPT), '--state', str(self.state),
                '--head', HEAD, '--branch', 'main' if attempt else 'topic',
                '--log', str(log), '--mode', 'post-merge-main' if attempt else 'heavy',
                '--manifest', str(manifest or (Path(str(log) + '.manifest.json'))),
                '--exit-code', str(exit_code)]
        if attempt:
            args += ['--attempt-pr', '7']
        return subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=30)

    def assert_no_publication(self):
        self.assertFalse((self.state / 'gate-logs').exists())
        self.assertFalse((self.state / 'heavy-gate-pass.tsv').exists())
        self.assertFalse((self.state / 'postmerge-heavy-7.attempt.json').exists())

    def padded_manifest(self, manifest, size):
        raw = Path(manifest).read_bytes().rstrip(b'\n')
        prefix = b',"ignored":"'
        suffix = b'"}'
        padding = size - len(raw[:-1]) - len(prefix) - len(suffix)
        self.assertGreaterEqual(padding, 0)
        return raw[:-1] + prefix + b'x' * padding + suffix

    def test_cli_rejects_symlink_with_bounded_message(self):
        target = self.root / 'target.log'; target.write_bytes(b'valid symlink payload')
        write_manifest(target, HEAD)
        link = self.root / 'link.log'; link.symlink_to(target)
        # Supply a matching manifest for the link path; leaf validation must reject first.
        Path(str(link) + '.manifest.json').write_bytes(Path(str(target) + '.manifest.json').read_bytes())
        result = self.invoke(link)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), MESSAGE)
        self.assert_no_publication()

    def test_cli_rejects_missing_log_with_exact_message(self):
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), MESSAGE)
        self.assert_no_publication()

    def test_cli_rejects_missing_manifest_with_exact_message(self):
        self.log.write_bytes(b'valid log')
        result = self.invoke(attempt=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), 'executing gate manifest required')
        self.assert_no_publication()

    def test_cli_accepts_exact_manifest_limit(self):
        self.log.write_bytes(b'valid log')
        manifest = write_manifest(self.log, HEAD)
        manifest.write_bytes(self.padded_manifest(manifest, MANIFEST_LIMIT))
        result = self.invoke(manifest=manifest)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_rejects_manifest_limit_plus_one_before_publication(self):
        self.log.write_bytes(b'valid log')
        manifest = write_manifest(self.log, HEAD, mode='post-merge-main')
        manifest.write_bytes(self.padded_manifest(manifest, MANIFEST_LIMIT + 1))
        result = self.invoke(manifest=manifest, attempt=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), MANIFEST_MESSAGE + ': limit exceeded')
        self.assert_no_publication()

    def test_cli_rejects_manifest_symlink_leaf(self):
        self.log.write_bytes(b'valid log')
        target = write_manifest(self.log, HEAD, mode='post-merge-main', output=self.root / 'target.manifest')
        link = self.root / 'link.manifest'
        link.symlink_to(target)
        result = self.invoke(manifest=link, attempt=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), MANIFEST_MESSAGE)
        self.assert_no_publication()

    def test_cli_accepts_manifest_beneath_symlinked_ancestor(self):
        self.log.write_bytes(b'valid log')
        directory = self.root / 'real-dir'; directory.mkdir()
        manifest = write_manifest(self.log, HEAD, output=directory / 'manifest.json')
        ancestor = self.root / 'linked-dir'; ancestor.symlink_to(directory, target_is_directory=True)
        result = self.invoke(manifest=ancestor / manifest.name)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_converts_manifest_recursion_error_to_refusal(self):
        self.log.write_bytes(b'valid log')
        manifest = self.root / 'deep.json'
        manifest.write_bytes(b'[' * 100000)
        result = self.invoke(manifest=manifest, attempt=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr.strip(), 'invalid executing gate manifest nesting')
        self.assert_no_publication()

    def test_cli_rejects_prefilled_fifo_with_bounded_message(self):
        fifo = self.root / 'fifo.log'; os.mkfifo(fifo)
        fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)
        self.addCleanup(os.close, fd)
        os.write(fd, b'valid fifo payload')
        # Manifest is valid for the FIFO payload.
        payload = self.root / 'payload.log'; payload.write_bytes(b'valid fifo payload')
        write_manifest(payload, HEAD)
        Path(str(fifo) + '.manifest.json').write_bytes(Path(str(payload) + '.manifest.json').read_bytes())
        result = self.invoke(fifo)
        self.assertEqual(result.returncode, 1)
        self.assertIn(MESSAGE, result.stderr)
        self.assert_no_publication()

    def test_cli_rejects_limit_plus_one_before_publication(self):
        self.log.write_bytes(b'x' * (LIMIT + 1)); write_manifest(self.log, HEAD)
        result = self.invoke()
        self.assertEqual(result.returncode, 1)
        self.assertIn(MESSAGE, result.stderr)
        self.assert_no_publication()

    def test_cli_overcap_failed_gate_refuses_without_attempt_file(self):
        self.log.write_bytes(b'x' * (LIMIT + 1))
        result = self.invoke(exit_code=1, attempt=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn(MESSAGE, result.stderr)
        self.assertFalse((self.state / 'postmerge-heavy-7.attempt.json').exists())
        self.assertFalse((self.state / 'gate-logs').exists())
        self.assertFalse((self.state / 'heavy-gate-pass.tsv').exists())
        # postmerge-heavy.sh maps recorder refusal to exit 4.
        self.assertIn('|| { keep_evidence=1; exit 4; }', (ROOT / 'sup/postmerge-heavy.sh').read_text())

    def test_cli_refuses_manifest_for_different_bytes(self):
        self.log.write_bytes(b'actual data')
        other = self.root / 'other.log'; other.write_bytes(b'different data')
        manifest = write_manifest(other, HEAD)
        result = self.invoke(manifest=manifest)
        self.assertEqual(result.returncode, 1)
        self.assertIn('gate log differs from manifest', result.stderr)
        self.assert_no_publication()

    def test_cli_accepts_exact_limit_regular_log(self):
        self.log.write_bytes(b'x' * LIMIT); write_manifest(self.log, HEAD)
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(MESSAGE, result.stderr)
        digest = hashlib.sha256(b'x' * LIMIT).hexdigest()
        self.assertEqual((self.state / 'gate-logs' / (digest + '.log')).read_bytes(), b'x' * LIMIT)
        self.assertIn(digest, (self.state / 'heavy-gate-pass.tsv').read_text())

    def test_cli_archive_and_digest_use_single_captured_bytes(self):
        self.log.write_bytes(b'captured original')
        manifest = write_manifest(self.log, HEAD)
        # Put a wrapper beside a copied CLI. Validation replaces the pathname only
        # after receiving the captured bytes; the archive must retain those bytes.
        copied = self.root / 'record-gate-pass.py'
        copied.write_text(SCRIPT.read_text())
        original_manifest = ROOT / 'sup/gate_manifest.py'
        source = original_manifest.read_text()
        (self.root / 'gate_manifest.py').write_text(source +
            '\nfrom pathlib import Path as _Path\n_original_validate = validate\n'
            'def validate(value, **kwargs):\n'
            f"    _Path({str(self.log)!r}).write_bytes(b'replacement pathname bytes')\n"
            '    return _original_validate(value, **kwargs)\n')
        digest = hashlib.sha256(b'captured original').hexdigest()
        result = subprocess.run([sys.executable, '-B', str(copied), '--state', str(self.state),
            '--head', HEAD, '--branch', 'topic', '--log', str(self.log), '--mode', 'heavy',
            '--manifest', str(manifest)], cwd=self.root, env=self.env,
            capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.state / 'gate-logs' / (digest + '.log')).read_bytes(), b'captured original')
        self.assertIn(digest, (self.state / 'heavy-gate-pass.tsv').read_text())


if __name__ == '__main__':
    unittest.main()
