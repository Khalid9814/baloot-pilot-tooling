"""Hosted existing-record resume guards after real full-proof validation."""
from unittest.mock import Mock,patch
from sup.tests import scope_authority_fixture as fixture
from scope_production import producer,authority
from agreement_producer_parts.task_context import measurement_source
import agreement_sources


class ScopeResumeFreshness(fixture.AuthorityFixture):
    def resume(self,change=None):
        plan=self.measure();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        before=(self.state/'plan-scopes/CHILD.json').read_bytes()
        original=producer.validate_record;verified=[];invoke=Mock(side_effect=AssertionError('new model during resume'))
        def race(*args,**kwargs):
            value=original(*args,**kwargs);verified.append(value)
            if change:change()
            return value
        with patch.object(producer,'validate_record',side_effect=race):
            if change:
                with self.assertRaises(ValueError):producer.produce(plan,row,provider,self.f.base,invoke)
            else:
                result=producer.produce(plan,row,provider,self.f.base,invoke)
                self.assertEqual(result['status'],'installed')
        self.assertEqual(len(verified),1);invoke.assert_not_called()
        self.assertEqual((self.state/'plan-scopes/CHILD.json').read_bytes(),before)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_valid_cached_record_resumes_without_new_models(self):self.resume()

    def test_mini_revoked_after_real_resume_validation_refuses_success(self):
        self.resume(lambda:self.e.seal(later='no'))

    def test_root_revoked_after_real_resume_validation_refuses_success(self):
        def revoke():
            block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
            self.e.ledger(self.e.extra+[block])
        self.resume(revoke)

    def test_primary_bytes_changed_after_real_resume_validation_refuse_success(self):
        self.e.child['notes']='Read tasks:source-context.md before measuring.'
        path=self.f.root/'source-context.md';path.write_text('Original approved source context.\n');self.e.seal()
        self.resume(lambda:path.write_text('Changed during full verification.\n'))

    def test_authority_guard_preserves_replay_without_live_reads(self):
        plan=self.measure();provider=self.provider(plan)
        measurement_source(provider,'CHILD',self.f.base)
        replay,_=self.replay(provider)
        with patch.object(agreement_sources,'read_regular',side_effect=AssertionError('live authority read in replay')):
            with authority.unchanged(replay):pass

    def test_root_revoked_after_final_new_record_validation_refuses_success(self):
        from sup.tests.scope_transaction_fixture import FixtureEffects
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        original=producer.validate_record;verified=[]
        def race(*args,**kwargs):
            result=original(*args,**kwargs);verified.append(result)
            if len(verified)==3:
                block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
                self.e.ledger(self.e.extra+[block])
            return result
        with patch.object(producer,'validate_record',side_effect=race),self.assertRaises(ValueError):
            producer.produce(plan,row,provider,self.f.base,FixtureEffects(provider,self.model))
        self.assertEqual(len(verified),3)
        # Installation already occurred before the final report validation;
        # retain the artifact for audit, but never report stale success.
        self.assertTrue((self.state/'plan-scopes/CHILD.json').is_file())
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_root_revoked_after_last_resume_canonical_check_is_caught_by_guard(self):
        plan=self.measure();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        original=authority.source;verified=[];invoke=Mock(side_effect=AssertionError('new model during resume'))
        def race(*args,**kwargs):
            result=original(*args,**kwargs);verified.append(result)
            if len(verified)==2:
                block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
                self.e.ledger(self.e.extra+[block])
            return result
        with patch.object(authority,'source',side_effect=race),self.assertRaises(ValueError):
            producer.produce(plan,row,provider,self.f.base,invoke)
        self.assertEqual(len(verified),2);invoke.assert_not_called()
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])
