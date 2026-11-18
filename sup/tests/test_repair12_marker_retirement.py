"""Exact-install stale marker recovery uses positive claim custody proof."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import state_generation as sg
import claim_identity


class MarkerRetirement(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.state = Path(self.temp.name)
        self.name = 'evidence-7.md'
        self.value = b'exact authority\n'
        (self.state / self.name).write_bytes(b'old authority\n')

    def manifest(self):
        import base64
        row = dict(data=base64.b64encode(self.value).decode(), sha256=sg.sha(self.value))
        return dict(version=1, files={self.name: row})

    def exact_install(self):
        return sg.install(self.state, self.manifest(), sg.snapshot(self.state, 'sknana'), exact_pr=7)

    def claim(self, pid=987654321):
        path = self.state / 'claimlock-7'
        path.mkdir()
        (path / 'holder').write_text(f'khalidWorks {pid}\n')
        (path / 'identity.json').write_text(json.dumps(dict(pid=pid, boot='fixture-boot', created=1.0)))
        (path / 'generation').write_text('a' * 32)
        (self.state / 'working-7').write_text(str(pid))
        return path

    def assert_deferred(self, result):
        self.assertIn(self.name, result['reconciliation']['deferred'])
        self.assertEqual((self.state / self.name).read_bytes(), b'old authority\n')

    def test_live_marker_defers_and_dead_holder_retires_then_converges_idempotently(self):
        claim = self.claim(1)
        with patch.object(claim_identity, 'absent', return_value=False), patch.object(claim_identity, 'dead', return_value=False):
            self.assert_deferred(self.exact_install())
        import shutil
        shutil.rmtree(claim)
        (self.state / 'working-7').unlink()
        claim = self.claim()
        result = self.exact_install()
        self.assertNotIn(self.name, result['reconciliation']['deferred'])
        self.assertEqual((self.state / self.name).read_bytes(), self.value)
        self.assertFalse(claim.exists())
        self.assertFalse((self.state / 'working-7').exists())
        again = self.exact_install()
        self.assertNotIn(self.name, again['reconciliation']['deferred'])
        self.assertEqual((self.state / self.name).read_bytes(), self.value)

    def test_malformed_claim_and_central_worker_disagreement_fail_closed(self):
        claim = self.claim()
        (claim / 'identity.json').write_text('{malformed')
        with patch.object(claim_identity, 'absent', return_value=False):
            self.assert_deferred(self.exact_install())
        self.assertTrue(claim.exists())
        (claim / 'identity.json').write_text(json.dumps(dict(pid=12, boot='x', created=1.0)))
        with patch.object(claim_identity, 'absent', return_value=False):
            self.assert_deferred(self.exact_install())
        self.assertTrue(claim.exists())

    def test_replacement_working_owner_and_interrupted_cleanup_defer(self):
        claim = self.claim()
        (self.state / 'working-7').write_text('replacement')
        self.assert_deferred(self.exact_install())
        (self.state / 'working-7').write_text('987654321')
        with patch.object(claim_identity.shutil, 'rmtree', side_effect=OSError('interrupted')):
            self.assert_deferred(self.exact_install())
        self.assertTrue(claim.exists())

    def test_nonretired_or_malformed_publication_keeps_dead_claim(self):
        import psutil
        live = dict(host='khalidWorks', identity=dict(pid=os.getpid(),
                    boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                    created=psutil.Process().create_time()))
        for publication in ('{malformed', json.dumps(live)):
            with self.subTest(publication=publication):
                claim = self.claim()
                (self.state / 'publication-7.json').write_text(publication)
                self.assert_deferred(self.exact_install())
                self.assertTrue(claim.exists())
                (self.state / 'publication-7.json').unlink()
                (self.state / 'working-7').unlink(missing_ok=True)
                import shutil
                shutil.rmtree(claim)
                (self.state / self.name).write_bytes(b'old authority\n')

    def test_periodic_install_never_retires_dead_holder_marker(self):
        claim = self.claim()
        baseline = sg.snapshot(self.state, 'sknana')
        sg.install(self.state, self.manifest(), baseline)
        self.assertTrue(claim.exists())
        (self.state / self.name).unlink(missing_ok=True)
        baseline = sg.snapshot(self.state, 'sknana')
        sg.install(self.state, self.manifest(), baseline, worker_output=True)
        self.assertTrue(claim.exists())
        self.assertTrue((self.state / 'working-7').exists())

    def test_other_pr_marker_is_never_modified(self):
        other = self.state / 'claimlock-8'
        other.mkdir()
        (other / 'holder').write_text('opaque')
        (self.state / 'working-8').write_text('opaque')
        self.claim()
        self.exact_install()
        self.assertTrue(other.exists())
        self.assertEqual((self.state / 'working-8').read_text(), 'opaque')


if __name__ == '__main__':
    unittest.main()
