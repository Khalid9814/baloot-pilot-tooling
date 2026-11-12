"""Light-gate authority uses public, pinned owner-chain fixture bytes only."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.tests import owner_fixture

ROOT = Path(__file__).resolve().parents[2]


class LightAuthority(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root/'state').mkdir()
        # G030: readable validated exclusion policy is mandatory.
        (self.root/'state/no-light-gate-codes').write_text('EXCLUDED\n')
        (self.root/'task.md').write_text('TASK_CODE: SAFE\n')

    def check(self, env):
        text = (ROOT/'gate.sh').read_text().replace('. /home/khalid/work/baloot-autopilot3/gate-summary.sh', '. '+str(ROOT/'gate-summary.sh'))
        code = text+f'\nD={ROOT}; W={self.root}; S={self.root}/state; gate_light_authorized ""\n'
        return subprocess.run(['bash', '-c', code], cwd=self.root, env=dict(os.environ, **env), capture_output=True, text=True, timeout=10)

    def test_g027_unchained_owner_looking_text_cannot_authorize(self):
        (self.root/'ledger').write_text('- 2026-11-12T00:00:00Z OWNER chat LIGHT-GATE Question: «(20a) unrelated yes?» Answer verbatim: «نعم»\n')
        p = self.check(dict(BALOOT_OWNER_LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'missing-chain')))
        self.assertNotEqual(p.returncode, 0)

    def test_g027_chained_global_scope_and_latest_revocation(self):
        env = owner_fixture.write(self.root)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        self.assertEqual(self.check(env).returncode, 0)
        ledger = (self.root/'ledger').read_text()
        question = re.search(r'OWNER chat LIGHT-GATE Question: «([^»]+)»', ledger)[1]
        revoke = '- 2026-11-12T00:00:00Z OWNER chat LIGHT-GATE Question: «'+question+'» Answer verbatim: «لا»\n'
        unrelated = '- 2026-11-12T00:01:00Z OWNER chat LIGHT-GATE Question: «(20a) only #99, unrelated?» Answer verbatim: «نعم»\n'
        env = owner_fixture.write(self.root, revoke+unrelated)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        self.assertNotEqual(self.check(env).returncode, 0)

    def test_g027_broken_chain_refuses_even_the_real_global_approval(self):
        env = owner_fixture.write(self.root)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        (self.root/'chain.tsv').write_text('broken chain\n')
        self.assertNotEqual(self.check(env).returncode, 0)

    def test_g027_unknown_later_scope_cannot_reuse_an_older_waiver(self):
        extra = '- 2026-11-12T00:00:00Z OWNER chat LIGHT-GATE Question: «(20a) stop all light gates?» Answer verbatim: «نعم»\n'
        env = owner_fixture.write(self.root, extra)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        self.assertNotEqual(self.check(env).returncode, 0)


if __name__ == '__main__': unittest.main()
