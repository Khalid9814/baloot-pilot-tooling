"""Entry wiring and closure checks for the finding target helper."""
import os
from pathlib import Path
import subprocess
import unittest

from sup.tests.review_fixture import prepare_cloud

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(os.environ.get('AUDIT8_B2_CLOUD', ROOT / 'baloot-autoreview-cloud.sh'))


class CloudReviewTargetsEntry(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_audit8_b2_cloud import Cloud

        Cloud.setUp(self)

    def adapter(self, name, body):
        path = self.root / 'bin' / name
        path.write_text(body)
        path.chmod(0o755)

    def test_stage_calls_the_helper_from_the_loader_directory(self):
        stage = (SOURCE.parent / 'sup/cloud_review/collect-results.sh').read_text()
        self.assertEqual(stage.count('python3 "$CLOUD_REVIEW_DIR/finding_targets.py"'), 1)
        self.assertNotIn("<<'FINDINGS'", stage)

    def test_missing_or_unreadable_helper_refuses_before_effects(self):
        prepare_cloud(self, {})
        entry = self.root / 'bridge.sh'
        text = SOURCE.read_text().replace('/home/khalid/work/baloot-autopilot3', str(self.root))
        entry.write_text(text)
        helper = self.root / 'sup/cloud_review/finding_targets.py'
        helper.unlink()
        expected = 'cloud review: missing or invalid module: finding_targets.py\n'
        for mode in ('preview', 'live', 'source'):
            with self.subTest(mode=mode):
                if mode == 'source':
                    command = ['bash', '-c', 'source "$1" || exit $?; declare -F', '_', str(entry)]
                else:
                    command = ['bash', str(entry)]
                preview = mode != 'live'
                proc = subprocess.run(command, capture_output=True, text=True,
                                      env=dict(self.env, BALOOT2_SHADOW='1' if preview else '0'))
                self.assertEqual(proc.returncode, 1)
                self.assertEqual(proc.stderr, expected)
                self.assertEqual(proc.stdout, '')
        helper.mkdir()
        proc = subprocess.run(['bash', str(entry)], capture_output=True, text=True,
                              env=dict(self.env, BALOOT2_SHADOW='1'))
        self.assertEqual(proc.returncode, 1)
        self.assertEqual(proc.stderr, expected)
        self.assertEqual(proc.stdout, '')

    def test_helper_is_loaded_from_the_entry_directory(self):
        helper = SOURCE.parent / 'sup/cloud_review/finding_targets.py'
        self.assertTrue(helper.is_file())
        profile = (SOURCE.parent / 'sup/task_close/source_profile.py')
        if profile.exists():
            self.assertIn('sup/cloud_review/finding_targets.py', profile.read_text())


if __name__ == '__main__':
    unittest.main()
