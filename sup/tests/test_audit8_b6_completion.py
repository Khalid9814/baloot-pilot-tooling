"""Candidate-scoped completion safety; cross-batch contract gaps remain explicit."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion
from sup.tests.test_enforce_0c import Provider,rec,slice_


class CompletionSafety(unittest.TestCase):
    def engine(self,slices,records,answers=None,plan_fields=None):
        p=Provider();p.owner.answers=answers or {}
        plan=dict(slices=slices,**(plan_fields or {}))
        return Completion(plan,records,p),p

    def test_f165_branch_choice_needs_choice_and_missing_dependencies_stay_open(self):
        choice=slice_('OWN-BETA-ENV',kind='OWNER')
        for answer,expected in [('نعم',False),('staging',True),('production',True)]:
            e,_=self.engine([choice],[rec(choice['slice_id'],kind='OWNER')],{choice['slice_id']:dict(answer=answer)})
            self.assertEqual(e.done(choice['slice_id']),expected)
        owner=slice_('OPERATION',kind='OWNER',depends_on=['REQUIRED'])
        e,_=self.engine([owner,slice_('REQUIRED')],[rec('OPERATION',kind='OWNER')],{'OPERATION':dict(answer='نعم')})
        self.assertFalse(e.done('OPERATION'))

    def test_f165_generic_staging_yes_lacks_action_and_target(self):
        owner=slice_('OWN-LR062-STAGING-RUN',kind='OWNER')
        e,_=self.engine([owner],[rec(owner['slice_id'],kind='OWNER')],{owner['slice_id']:dict(answer='نعم')})
        self.assertFalse(e.done(owner['slice_id']))
        for answer,expected in [('authorize LR062-STAGING-RUN at '+'a'*40,True),
                                ('authorize LR062-STAGING-RUN',False),
                                ('authorize DIFFERENT at '+'a'*40,False)]:
            e,_=self.engine([owner],[rec(owner['slice_id'],kind='OWNER')],{owner['slice_id']:dict(answer=answer)})
            self.assertEqual(e.done(owner['slice_id']),expected)

    def test_f167_only_declared_deferral_set_is_deferred(self):
        owner=slice_('OWNER-ZOHO-1',kind='OWNER',optional=True)
        executed=slice_('OWNER-ZOHO-1-EXECUTED',depends_on=[owner['slice_id']])
        launch=slice_('OWN-LAUNCH-ACCEPT',kind='OWNER',depends_on=[executed['slice_id']])
        e,_=self.engine([owner,executed,launch],[rec(owner['slice_id'],kind='OWNER',outcome='DEFERRED')],{owner['slice_id']:dict(answer='DEFER')},dict(deferral_sets={owner['slice_id']:dict(deferred=[owner['slice_id'],executed['slice_id']],edges_cut_by_owner_mini_replan=[[launch['slice_id'],executed['slice_id']]])}))
        self.assertEqual(e.deferred(),{owner['slice_id'],executed['slice_id']})
        self.assertIsNone(e.admission_problem(launch))
        self.assertFalse(e.dependency(executed['slice_id'],launch['slice_id'])) # no unapproved edge cut

    def test_f193_failed_disposition_does_not_authorize(self):
        pr=dict(number=7,merge_commit_sha='a'*40)
        for outcome,expected in [('FAIL',False),('REVOKED',False),('PASS',True)]:
            row=rec('S',kind='LOCAL-GATE-DISPOSITION',outcome=outcome)
            e,p=self.engine([], [row], {'#7':dict(answer='نعم',question='#7 '+'a'*40)})
            p.postmerge_attempted=lambda _:True
            self.assertEqual(e.local_disposition('S',pr),expected)
        e,p=self.engine([], [rec('S',kind='LOCAL-GATE-DISPOSITION'),rec('S',kind='CHECK',outcome='FAIL',attempt=2)], {'#7':dict(answer='نعم',question='#7 '+'a'*40)})
        p.postmerge_attempted=lambda _:True
        self.assertFalse(e.local_disposition('S',pr))


if __name__=='__main__': unittest.main()
