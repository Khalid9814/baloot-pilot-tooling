"""Hosted current Owner guards and verified old-base replacement; no live effects."""
from scope_production.source_context import canonical,digest
import json
import os
from unittest.mock import patch
from sup.tests import scope_authority_fixture as fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from scope_production.adapters import Models
from scope_production.producer import produce,install
from scope_production import authority,contract
from scope_production.admission import lease
from agreement_producer_parts.task_context import measurement_source,verified_row


class CurrentEffects(FixtureEffects):
    prepare=Models.prepare  # real source/Owner/reservation/governor preparation


class ScopeCurrentAuthority(fixture.AuthorityFixture):
    def green(self):
        (self.state/'load-level').write_text('LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=1000\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def run_current(self,callback):
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        self.green()
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'),lease(self.state,'CHILD') as descriptor,patch('time.time',return_value=1000):
            effects=CurrentEffects(provider,callback)
            effects.reservation_fd=descriptor;effects.admission_root=self.state
            return produce(plan,row,provider,self.f.base,effects)

    def revoke_root(self):
        block=self.f.approval.replace('2026-11-11T08:05:41Z','2026-11-13T08:05:41Z').replace('اعتمد الخطة','لا')
        self.e.ledger(self.e.extra+[block])

    def test_current_mini_and_root_revocation_between_phases_prevents_next_effect(self):
        for mode in ('mini','root'):
            with self.subTest(mode=mode):
                self.e.seal();self.calls=[]
                # A distinct state per case avoids treating prior proof as a new call.
                directory=self.state/'plan-scope-measurements'
                if directory.exists():
                    import shutil
                    shutil.rmtree(directory)
                def callback(agent,stage,subject):
                    result=self.model(agent,stage,subject)
                    if stage=='discover':
                        if mode=='mini':self.e.seal(later='no')
                        else:self.revoke_root()
                    return result
                with self.assertRaises(ValueError):self.run_current(callback)
                self.assertEqual(self.calls,['discover'])
                self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())

    def test_current_owner_revoked_after_final_review_blocks_install(self):
        def callback(agent,stage,subject):
            result=self.model(agent,stage,subject)
            if stage=='review-claude':self.e.seal(later='no')
            return result
        with self.assertRaises(ValueError):self.run_current(callback)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())

    def test_preparation_rechecks_owner_despite_reusing_provider_and_old_scope_shape(self):
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        subject=dict(slice_id='CHILD',base=self.f.base,objective=row['objective'],source_sha256=plan['_source_sha256'],
            source_context=canonical(plan,row),source_context_sha256=digest(plan,row),
            original_expected_files=row['expected_files'],open_entries=contract.open_entries(row),owner_scope=None,primary_sources={})
        authority.subject(provider,subject)
        self.e.seal(later='no')
        with self.assertRaises(ValueError):authority.subject(provider,subject)

    def test_valid_old_base_is_fully_verified_then_renewed_with_exact_replacement_digest(self):
        first=self.measure();provider=self.provider(first)
        wrapper=self.state/'plan-scopes/CHILD.json';old=wrapper.read_bytes()
        newbase='c'*40;self.bases.add(newbase);self.f.base=newbase
        with self.assertRaisesRegex(ValueError,'scope base differs'):verified_row(provider,'CHILD',newbase)
        row,_,_,replacement=measurement_source(provider,'CHILD',newbase)
        self.assertEqual(replacement,contract.sha(old))
        self.assertNotIn('scope_measurement',row)
        self.assertEqual(row['expected_files'],self.e.child['expected_files'])
        self.assertEqual(wrapper.read_bytes(),old)
        produce(first,row,provider,newbase,FixtureEffects(provider,self.model))
        self.assertNotEqual(wrapper.read_bytes(),old)
        actual=verified_row(provider,'CHILD',newbase)
        self.assertEqual(actual['scope_measurement']['base'],newbase)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude']*2)

    def test_tampered_old_record_is_never_removed_or_used_for_pending_renewal(self):
        plan=self.measure();provider=self.provider(plan)
        path=self.state/'plan-scopes/CHILD.json';before=path.read_bytes()+b'broken';path.write_bytes(before)
        self.bases.add('c'*40)
        with self.assertRaises(ValueError):measurement_source(provider,'CHILD','c'*40)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(len(self.calls),4)

    def test_current_record_race_rejects_explicit_replacement_without_overwrite(self):
        plan=self.measure();provider=self.provider(plan)
        path=self.state/'plan-scopes/CHILD.json';record=json.loads(path.read_bytes())
        row,_,_,replacement=measurement_source(provider,'CHILD',self.f.base)
        self.assertIsNotNone(replacement)
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'replacement identity changed'):
            install(plan,row,record,provider,'0'*64)
        self.assertEqual(path.read_bytes(),before)

    def test_rehashed_wrong_base_payload_cannot_borrow_the_old_full_proofs(self):
        from scope_production.storage import retain
        plan=self.measure();provider=self.provider(plan)
        path=self.state/'plan-scopes/CHILD.json';record=json.loads(path.read_bytes())
        payload=contract.record_artifact(provider,record['proposal'])
        payload['base']='c'*40;self.bases.add(payload['base'])
        record['proposal']=retain(self.state,payload);path.write_text(json.dumps(record))
        before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,'differs|differ|proof'):
            measurement_source(provider,'CHILD','c'*40)
        self.assertEqual(path.read_bytes(),before);self.assertEqual(len(self.calls),4)

    def test_wrapper_changed_after_canonical_verification_is_not_a_replacement_token(self):
        from agreement_producer_parts import task_context
        plan=self.measure();provider=self.provider(plan);path=self.state/'plan-scopes/CHILD.json'
        verified=task_context._verified
        changed=path.read_bytes()+b' changed during capture'
        def race(*args,**kwargs):
            result=verified(*args,**kwargs);path.write_bytes(changed);return result
        with patch.object(task_context,'_verified',side_effect=race),self.assertRaisesRegex(ValueError,'wrapper changed'):
            task_context.measurement_source(provider,'CHILD',self.f.base)
        self.assertEqual(path.read_bytes(),changed);self.assertEqual(len(self.calls),4)

    def test_caller_effective_json_cannot_change_authority_or_trigger_an_effect(self):
        from unittest.mock import Mock
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        callback=Mock(side_effect=AssertionError('unapproved source invoked a model'))
        with self.assertRaisesRegex(ValueError,'current approved canonical row'):
            produce(plan,dict(row,acceptance='weakened caller acceptance'),provider,self.f.base,FixtureEffects(provider,callback))
        callback.assert_not_called()
        self.assertFalse((self.state/'plan-scope-measurements').exists())
