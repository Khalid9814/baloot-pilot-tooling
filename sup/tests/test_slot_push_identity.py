"""F02: publication fencing receives the selected PR, not ambient shell state."""
import os; from sup.checks.baloot_source import read_baloot
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = read_baloot(ROOT/'baloot.sh')
FUNCTION = re.search(r'^gpush\(\) \{.*?^\}', SOURCE, re.M|re.S)[0]


class SlotPushIdentity(unittest.TestCase):
    def run_push(self, ambient='', selected='7'):
        script = '''set -uo pipefail
D=/tools; S=/state; br=feature
log(){ :; }
git(){ echo 1111111111111111111111111111111111111111; }
python3(){ printf '%s\\n' "$@"; }
''' + ambient + '\n' + FUNCTION + '\n' + 'gpush '+selected+' -q origin HEAD:feature\n'
        return subprocess.run(['bash','-c',script],env=os.environ,text=True,capture_output=True)

    def test_unset_ambient_pr_cannot_break_new_candidate_push(self):
        r=self.run_push()
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines()[2],'7')
        self.assertEqual(r.stdout.splitlines()[4:],['--','git','push','-q','origin','HEAD:feature'])

    def test_previous_rejected_candidate_cannot_supply_push_identity(self):
        r=self.run_push('pr=99')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(r.stdout.splitlines()[2],'7')

    def test_invalid_selected_identity_is_rejected_before_fence(self):
        for value in ('0','bad','-7'):
            with self.subTest(value=value):
                r=self.run_push('pr=99',value)
                self.assertNotEqual(r.returncode,0)
                self.assertFalse(r.stdout)

    def test_candidate_call_passes_selected_identity_explicitly(self):
        self.assertIn('if pe=$(gpush "$next" -q origin "HEAD:$br" 2>&1); then',SOURCE)


if __name__=='__main__':unittest.main()
