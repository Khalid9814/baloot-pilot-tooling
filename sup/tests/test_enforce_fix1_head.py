"""Run baloot's actual cache-consumption block at two different heads."""
from pathlib import Path
import subprocess; from sup.checks.baloot_source import read_baloot
import tempfile
import unittest
SUP=Path(__file__).resolve().parents[1]

class ReviewHead(unittest.TestCase):
    def test_slot_never_reuses_same_patch_from_another_head(self):
        text=read_baloot(SUP.parent/'baloot.sh')
        start=text.index('  if [ ! -e "$S/reviewed" ]; then\n    cd ')
        end=text.index('  if [ ! -e "$S/reviewed" ]; then',start+8)
        body=text[start:end]
        for record,expected in [('c'*40,False),('a'*40+' '+'c'*40,False),('b'*40+' '+'c'*40,True)]:
            with self.subTest(record=record),tempfile.TemporaryDirectory() as d:
                r=Path(d);(r/'repo').mkdir();(r/'approved-7').write_text(record+'\n')
                stub='git() { case "$1" in diff) echo patch;; rev-parse) echo '+('b'*40)+';; esac; }; pilot_patch_id() { echo '+('c'*40)+'; }; gh() { :; }; log() { :; }; '
                p=subprocess.run(['bash','-c','S="$1"; W="$1"; pr=7; hbr=topic; '+stub+body,'_',d],capture_output=True,text=True)
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertEqual((r/'reviewed').exists(),expected)
