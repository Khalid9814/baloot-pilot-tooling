"""F07: publish review inputs before consuming a review over those inputs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
TEXT=(ROOT/'mergegate.sh').read_text()


class ReviewBodyOrder(unittest.TestCase):
    def test_edit_yields_before_review_and_later_review_sees_published_body(self):
        start=TEXT.index('  # Final-state inputs')
        end=TEXT.index('  # Publish both collected decisions',start)
        block=TEXT[start:end]
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);(root/'sup').mkdir();(root/'state').mkdir()
            (root/'sup/final-state-body.sh').write_text('echo final > "$D/body"; echo edit >> "$D/events"\n')
            (root/'state/sup-reviewed').write_text('7 '+('a'*40)+'\n')
            script='''export D="$1"; S="$D/state"; LOG="$D/log"; pr=7; GATE_SHA='''+('a'*40)+'''
log(){ :; }
review_state(){ echo review >> "$D/events"; [ "$(cat "$D/body")" = final ] && echo "PASS review-url"; }
gate(){
'''+block+'''echo accepted >> "$D/events"
}
gate
'''
            def run():return subprocess.run(['bash','-c',script,'_',td],capture_output=True,text=True)
            first=run();self.assertEqual(first.returncode,1,first.stderr)
            self.assertEqual((root/'events').read_text().splitlines(),['edit'])
            second=run();self.assertEqual(second.returncode,0,second.stderr)
            self.assertEqual((root/'events').read_text().splitlines(),['edit','review','accepted'])
            self.assertLess(TEXT.index('final-state-body.sh',start),TEXT.index('rv=$(review_state',start))

    def test_authored_body_and_even_generated_block_changes_remain_review_inputs(self):
        import sys
        sys.path.insert(0,str(ROOT/'sup'))
        from review_contract import task_body
        original='TASK_CODE: A\nEXPECTED_FILES: a.py\n'
        self.assertNotEqual(task_body(original),task_body(original.replace('a.py','b.py')))
        generated='<!-- final-state:begin -->\nScope change\n<!-- final-state:end -->\n'
        self.assertNotEqual(task_body(original),task_body(generated+original))


if __name__=='__main__':unittest.main()
