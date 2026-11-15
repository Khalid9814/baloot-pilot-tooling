"""Hosted parent postcondition guards after its last real canonical proof check."""
from types import SimpleNamespace
from unittest.mock import patch
from sup.tests import scope_authority_fixture as fixture
from scope_production import remedy,context
from agreement_producer_parts import task_context


class ScopeCompletedFreshness(fixture.AuthorityFixture):
    def completed(self,change=None):
        plan=self.measure();provider=self.provider(plan)
        row=next(s for s in plan['slices'] if s['slice_id']=='CHILD');args=SimpleNamespace()
        with patch.object(context,'provider',return_value=provider):
            expected=remedy.source_identity(plan,row,args,self.f.base)
            original=task_context.measurement_source;verified=[]
            def race(*a,**kw):
                result=original(*a,**kw);verified.append(result)
                if change:change()
                return result
            with patch.object(task_context,'measurement_source',side_effect=race):
                if change:
                    with self.assertRaises(ValueError):remedy.completed(plan,row,args,self.f.base,expected)
                else:
                    result=remedy.completed(plan,row,args,self.f.base,expected)
                    self.assertEqual(result,row['scope_measurement'])
        self.assertEqual(len(verified),1)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_complete_current_record_passes_full_canonical_postcondition(self):self.completed()

    def test_mini_revocation_after_final_canonical_verification_refuses_completion(self):
        self.completed(lambda:self.e.seal(later='no'))

    def test_root_revocation_after_final_canonical_verification_refuses_completion(self):
        def revoke():
            block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
            self.e.ledger(self.e.extra+[block])
        self.completed(revoke)
