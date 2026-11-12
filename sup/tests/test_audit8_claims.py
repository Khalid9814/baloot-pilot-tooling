"""Exercise actual serialized claims without any live host or PR operations."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

SUP = Path(__file__).resolve().parents[1]


class Claims(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)

    def run_claim(self, *args):
        if args[:1]==('claim',) and len(args)>2 and args[2]=='sknana':args=(*args,'fixture-boot',1.0)
        if args[:1]==('release',) and len(args)==4:
            args=(*args,(self.state/'claimlock-7/generation').read_text().strip())
        return subprocess.run(['bash', str(SUP / 'claim.sh'), *map(str, args)],
                              env=dict(os.environ, BALOOT_STATE=str(self.state)), capture_output=True, text=True)

    def age(self, seconds):
        stamp = time.time() - seconds
        os.utime(self.state / 'claimlock-7', (stamp, stamp))

    def test_a2_4_identity_free_release_keeps_live_local_holder(self):
        self.assertEqual(self.run_claim('claim', 7, 'khalidWorks', os.getpid()).returncode, 0)
        self.assertEqual(self.run_claim('release', 7).returncode, 0)
        self.assertTrue((self.state / 'claimlock-7').exists())
        self.assertEqual(self.run_claim('release', 7, 'khalidWorks', os.getpid()).returncode, 0)
        self.assertFalse((self.state / 'claimlock-7').exists())

    def test_a2_5_outage_or_stale_remote_observation_never_proves_death(self):
        self.assertEqual(self.run_claim('claim', 7, 'sknana', 123).returncode, 0)
        self.age(200 * 60)
        for contents in (None, '', '7\n'):
            with self.subTest(contents=contents):
                if contents is not None:
                    p = self.state / 'sknana-working.txt'; p.write_text(contents)
                    old = time.time() - 600; os.utime(p, (old, old))
                self.assertNotEqual(self.run_claim('claim', 7, 'khalidWorks', os.getpid()).returncode, 0)
                self.assertEqual((self.state / 'claimlock-7/holder').read_text().split(), ['sknana', '123'])

    def test_fresh_absence_can_recover_old_remote_claim_and_dead_local_claim(self):
        self.run_claim('claim', 7, 'sknana', 123); self.age(15 * 60)
        (self.state / 'sknana-working.json').write_text(json.dumps(dict(complete=True,generated=time.time()+.001,boot='fixture-boot',processes={})))
        time.sleep(.002)
        self.assertEqual(self.run_claim('claim', 7, 'khalidWorks', os.getpid()).returncode, 0)
        (self.state / 'claimlock-7/holder').write_text('khalidWorks 999999999\n')
        self.assertEqual(self.run_claim('release', 7).returncode, 0)
        self.assertFalse((self.state / 'claimlock-7').exists())
