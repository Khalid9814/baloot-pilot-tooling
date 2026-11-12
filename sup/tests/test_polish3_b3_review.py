"""Only cloud mode may enter the executable review contract (G032/G103)."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]

class ReviewMode(unittest.TestCase):
    def run_mode(self, mode, shadow='0'):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root/'autoreview').mkdir()
            if mode is not None: (root/'autoreview/MODE').write_text(mode)
            (root/'baloot-autoreview-cloud.sh').write_text('echo CLOUD_DISPATCH\n')
            script = root/'review.sh'
            script.write_text((ROOT/'baloot-autoreview.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(root)))
            result = subprocess.run(['bash', str(script)], env={**os.environ, 'BALOOT2_SHADOW':shadow, 'DRYRUN':''}, capture_output=True, text=True, timeout=5)
            return result, sorted(p.name for p in (root/'autoreview').iterdir())

    def test_G032_missing_unknown_and_local_modes_refuse_before_side_effects(self):
        for mode in (None, '', 'unknown', 'local', 'cloud\nlocal'):
            with self.subTest(mode=mode):
                result, paths = self.run_mode(mode)
                self.assertEqual(result.returncode, 2, result.stdout+result.stderr)
                self.assertIn('MODE', result.stderr)
                self.assertIn('cloud', result.stderr)
                self.assertEqual(paths, [] if mode is None else ['MODE'])

    def test_G032_explicit_cloud_dispatches_and_preview_is_read_only(self):
        result, paths = self.run_mode('cloud\n')
        self.assertEqual((result.returncode, result.stdout), (0, 'CLOUD_DISPATCH\n'))
        result, paths = self.run_mode(None, shadow='1')
        self.assertEqual(result.returncode, 0)
        self.assertIn('preview', result.stdout)
        self.assertEqual(paths, [])

    def test_G103_disabled_local_cannot_complete_from_older_evidence(self):
        # A poisoned cloud source would execute when the legacy local path sourced it.
        # Explicit local must exit before sourcing or launching any collector.
        result, paths = self.run_mode('local')
        self.assertNotIn('CLOUD_DISPATCH', result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertNotIn('done', paths)
