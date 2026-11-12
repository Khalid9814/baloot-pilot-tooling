"""Case s: exact-head approval priority and readiness, offline."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from merge_slot import ordered,askable,required_green


def row(n,**kw):
    r=dict(number=n,head='a'*40,github=False,owner_merge=False,approved=False,prepared=True,
           held=False,up_to_date=True,green=True,no_red=True,review_pass=True)
    r.update(kw); return r


class CaseS(unittest.TestCase):
    def test_s_approved_current_head_is_next_over_any_other_priority(self):
        rows=[row(1,priority=True),row(2),row(9,github=True,approved=True)]
        self.assertEqual([r['number'] for r in ordered(rows)],[9,1,2])
        rows[2]['approved']=False
        self.assertEqual([r['number'] for r in ordered(rows)],[1,2])
    def test_s_requests_only_fresh_green_independently_reviewed_heads(self):
        self.assertTrue(askable(row(2,github=True)))
        for key in ['up_to_date','review_pass']:
            self.assertFalse(askable(row(2,github=True,**{key:False})))
        # GITHUB-EARLY-DIFF-ASK asks reviewed drafts before Ready-only CI.
        self.assertTrue(askable(row(2,github=True,green=False)))
        self.assertFalse(askable(row(2,github=True,owner_merge=True)))
        self.assertTrue(askable(row(2,owner_merge=True),'MERGE-APPROVAL'))
        self.assertFalse(askable(row(2,owner_merge=True,green=False),'MERGE-APPROVAL'))
    def test_s_required_ci_never_waived(self):
        self.assertTrue(required_green('CI / quality\tcompleted\tsuccess\n',['quality']))
        for text in ['', 'CI / quality\tqueued\tsuccess\n','CI / quality\tcompleted\tskipped\n',
                     'CI / quality\tcompleted\tfailure\n','CI / unrelated\tcompleted\tsuccess\n']:
            self.assertFalse(required_green(text,['quality']))
    def test_s_owner_merge_never_treated_as_github_priority(self):
        self.assertEqual([r['number'] for r in ordered([row(2),row(1,owner_merge=True,github=True,approved=True)])],[2])

    def test_s_actual_guard_refuses_a_different_winner(self):
        from unittest.mock import patch
        import merge_slot
        import tempfile
        # Row-ordering fixture has no ruleset execution; that provider otherwise
        # reads the installed plan/GitHub despite the offline collected rows.
        with tempfile.TemporaryDirectory() as d, patch.object(merge_slot,'ruleset_execution',return_value=None), patch.object(merge_slot,'collect',return_value=[row(1),row(9,github=True,approved=True)]):
            self.assertEqual(merge_slot.main(['guard','--pr','1','--state',d]),12)
            self.assertEqual(merge_slot.main(['guard','--pr','9','--state',d]),0)
        with tempfile.TemporaryDirectory() as d, patch.object(merge_slot,'ruleset_execution',return_value=None), patch.object(merge_slot,'collect',return_value=[row(1),row(9,github=True,approved=True,green=False)]):
            self.assertEqual(merge_slot.main(['guard','--pr','1','--state',d]),12)


if __name__=='__main__':unittest.main()
