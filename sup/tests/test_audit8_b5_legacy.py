"""The retired legacy entrypoint must never compete with the canonical service."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


class LegacyRetirement(unittest.TestCase):
    def run_legacy(self, shadow, scenario):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Execute the complete entrypoint against recording fakes, never live paths.
            (root / 'sup').mkdir()
            (root / 'baloot-runs').mkdir()
            (root / 'sup/shadow.sh').write_text('')
            record = root / 'calls'
            fake = root / 'bin'; fake.mkdir()
            for tool in ('gh', 'git', 'codex', 'npm', 'python3'):
                p = fake / tool
                p.write_text('#!/bin/bash\necho "$0 $*" >> "$RECORD"\nexit 42\n')
                p.chmod(0o755)
            source = (ROOT / 'autopilot.sh').read_text().replace('/home/khalid/work/baloot-autopilot3', str(root))
            source = source.replace('export PATH=/home/khalid/.npm-global/bin:/usr/local/bin:/usr/bin:/bin',
                                    'export PATH="$FAKE_BIN:/usr/bin:/bin"')
            script = root / 'autopilot.sh'; script.write_text(source)
            r = subprocess.run(['bash', str(script)], capture_output=True, text=True, timeout=5,
                env={**os.environ, 'BALOOT2_SHADOW': str(shadow), 'RECORD': str(record),
                     'FAKE_BIN': str(fake), 'SCENARIO': scenario})
            self.assertFalse(record.exists(), f'{scenario}: legacy controller contacted external tool')
            self.assertEqual(r.returncode, 0)
            self.assertIn('retired', r.stderr)
            self.assertIn('baloot.sh', r.stderr)

    def test_F220_shadow_cannot_mutate_live_issues(self): self.run_legacy(1, 'ready issue')
    def test_F221_live_cannot_close_modern_failed_pr(self): self.run_legacy(0, 'failed modern PR')
    def test_F222_no_packet_cannot_launch_or_publish(self): self.run_legacy(0, 'missing task packet')
    def test_F224_cannot_enable_independent_auto_merge(self): self.run_legacy(0, 'stale Codex approval')
    def test_F223_cannot_push_commit_created_after_gate(self): self.run_legacy(0, 'unverified commit')
    def test_F225_cannot_consume_issue_queue_claim(self): self.run_legacy(0, 'interrupted claim')


if __name__ == '__main__': unittest.main()
