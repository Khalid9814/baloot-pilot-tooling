"""Lease-token boundaries for the 18b review and publisher consumers."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
sys.path.insert(0, str(SUP))


class ClaimLeaseConsumers(unittest.TestCase):
    def test_cloud_review_publication_requires_the_active_token(self):
        shell = (
            '. "$A/sup/cloud_review/publication.sh"\n'
            'n=7; h=; REVIEW_CLAIM=7; REVIEW_CLAIM_TOKEN=\n'
            'cloud_publish true\n'
        )
        result = subprocess.run(
            ['bash', '-c', shell],
            env=dict(os.environ, A=str(ROOT), S='/tmp/unused',
                     REVIEW_CLAIM_GENERATION='generation'),
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'claim lease token required')

    def test_publisher_rejects_generation_only_invocation(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / 'state'
            state.mkdir()
            result = subprocess.run(
                [sys.executable, str(SUP / 'lease-publish.py'), '--state', str(state),
                 '--pr', '7', '--host', 'khalidWorks', '--pid', str(os.getpid()),
                 '--generation', '0' * 32, '--', sys.executable, '-c', 'pass'],
                env={key: value for key, value in os.environ.items() if key != 'CLAIM_TOKEN'},
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stderr.strip(), 'claim lease token required')


if __name__ == '__main__':
    unittest.main()
