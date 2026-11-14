"""F14: a lost merge response must still reach normal completion accounting."""
from pathlib import Path
import subprocess; from sup.checks.baloot_source import read_baloot
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
SOURCE=read_baloot(ROOT/'baloot.sh')


class AmbiguousMergeAccounting(unittest.TestCase):
    def test_confirmed_ambiguous_merge_retains_slot_until_count_and_tracker(self):
        start=SOURCE.index('    if [ "$(gh api "repos/$R/pulls/$pr" --jq .merged')
        ambiguous=SOURCE[start:SOURCE.index('    _mf=',start)]
        start=SOURCE.index('  if [ "$state" = MERGED ]; then')
        normal=SOURCE[start:SOURCE.index('  if [ "$state" = CLOSED ];',start)]
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for name,value in (('current','7 /run'),('merged','0'),('fix','1'),('reviewed','head')):(root/name).write_text(value)
            pre='''S="$1"; D="$1"; pr=7; R=fixture; GOAL=10; state=MERGED
log(){ echo "$*" >> "$S/events"; }
tg(){ echo notify >> "$S/events"; }
gh(){ echo true; }
slot_merge_reconcile(){ echo reconcile >> "$S/events"; }
systemd-run(){ echo tracker >> "$S/events"; }
'''
            def run(code):return subprocess.run(['bash','-c',pre+code,'_',td],capture_output=True,text=True)
            result=run(ambiguous);self.assertEqual(result.returncode,0,result.stderr)
            self.assertTrue((root/'current').exists())
            self.assertEqual((root/'merged').read_text(),'0')
            tick='[ -s "$S/current" ] || exit 0\nmerged=$(cat "$S/merged")\n'+normal
            result=run(tick);self.assertEqual(result.returncode,0,result.stderr)
            self.assertFalse((root/'current').exists())
            self.assertEqual((root/'merged').read_text().strip(),'1')
            self.assertEqual((root/'events').read_text().splitlines().count('tracker'),1)
            run(tick)
            self.assertEqual((root/'merged').read_text().strip(),'1')
            self.assertEqual((root/'events').read_text().splitlines().count('tracker'),1)


if __name__=='__main__':unittest.main()
