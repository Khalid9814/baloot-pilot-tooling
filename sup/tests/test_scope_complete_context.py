"""Hosted complete source context binding through actual proofs and current MINI."""
import contextlib
import copy
import json
import unittest
from unittest.mock import Mock,patch
from sup.tests import scope_authority_fixture as fixture
from sup.tests import test_scope_phase_authority as phase_fixture
from sup.tests import test_scope_install_freshness as install_fixture
from sup.tests import test_scope_resume_freshness as resume_fixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from scope_production import contract,producer,source_context
from scope_production.adapters import Models
from agreement_producer_parts.task_context import measurement_source,verified_row


class ScopeCompleteContext(unittest.TestCase):
    def fixture(self,kind=fixture.AuthorityFixture):
        f=kind();f.setUp();self.addCleanup(f.doCleanups)
        return f

    def revise(self,f,key):
        before=copy.deepcopy(f.e.child)
        f.e.child[key]={'obligation':['Unquoted newly approved detector requirement']} if key=='new_authoritative_field' else 'Unquoted newly approved detector requirement'
        f.e.seal()
        for kept in ('objective','expected_files','expected_files_open'):
            self.assertEqual(f.e.child[kept],before[kept])
        return before

    def test_reapproved_plain_acceptance_notes_and_unknown_field_refuse_prepared_effect_and_recovery(self):
        for key in ('acceptance','notes','new_authoritative_field'):
            with self.subTest(key=key):
                f=self.fixture(phase_fixture.ScopePhaseAuthority);p=f.provider(f.plan())
                with contextlib.contextmanager(f.prepare)(p) as (models,raw):
                    request=json.loads(raw)['request'];before=self.revise(f,key)
                    self.assertEqual(request['source_context']['row'],before)
                    current,plan,view,_=measurement_source(p,'CHILD',f.f.base)
                    self.assertNotEqual(request['source_context_sha256'],source_context.digest(plan,current))
                    self.assertEqual(request['primary_sources'],{})
                    with patch('isolate_parts.scope_runner.invoke') as boundary:
                        for call in (lambda:models.execute(raw,models.reservation_fd),lambda:models.recover(raw),
                                     lambda:models.prepare('Codex','discover',request)):
                            with self.assertRaisesRegex(ValueError,'canonical source context differs'):call()
                        boundary.assert_not_called()

    def test_all_model_phases_receive_complete_context_and_proofs_bind_it(self):
        f=self.fixture();f.e.child.update(acceptance='Plain requirement',notes='Plain rationale',
            new_authoritative_field={'not_allowlisted':['A new primary obligation']});f.e.seal()
        plan=f.plan();p=f.provider(plan);row,_,_,_=measurement_source(p,'CHILD',f.f.base)
        observed=[]
        def model(agent,stage,request):
            observed.append((stage,copy.deepcopy(request)))
            self.assertEqual(request['source_context'],source_context.canonical(plan,row))
            subject=request['proposal'] if stage.startswith('review-') else request
            self.assertEqual(subject['source_context_sha256'],source_context.digest(plan,row))
            return f.model(agent,stage,request)
        producer.produce(plan,row,p,f.f.base,FixtureEffects(p,model))
        self.assertEqual([s for s,r in observed],['discover','measure','review-codex','review-claude'])
        wrapper=json.loads((f.state/'plan-scopes/CHILD.json').read_bytes())
        payload,_=contract.validate_record(plan,row,wrapper,p)
        self.assertEqual(payload['source_context_sha256'],source_context.digest(plan,row))
        replay,_=f.replay(p)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live read during captured proof replay')):
            self.assertEqual(contract.validate_record(plan,row,wrapper,replay)[0],payload)
        # A valid unchanged record also resumes without resampling any phase.
        result=producer.produce(plan,row,p,f.f.base,Mock(side_effect=AssertionError('unexpected effect')))
        self.assertEqual(result['status'],'installed');self.assertEqual(len(f.calls),4)

    def test_reapproved_plain_context_refuses_retained_record_cached_proof_replay_and_install(self):
        for key in ('acceptance','notes'):
            with self.subTest(key=key):
                f=self.fixture(phase_fixture.ScopePhaseAuthority);plan=f.measure();p=f.provider(plan)
                path=f.state/'plan-scopes/CHILD.json';before=path.read_bytes();record=json.loads(before)
                row,_,_,_=measurement_source(p,'CHILD',f.f.base)
                catalog,first=f.catalog(p)
                models=Models(state=f.state,provider=p,proof_catalog=catalog,codex_model='fake-Codex',claude_model='fake-Claude')
                raw=models.prepare('Codex','discover',first['envelope']['request'])
                self.revise(f,key)
                with patch('isolate_parts.scope_runner.invoke') as boundary:
                    for call in (lambda:models.consume(first['proof'],raw),lambda:models.recover(raw),
                                 lambda:models.execute(raw,None),lambda:verified_row(p,'CHILD',f.f.base),
                                 lambda:producer.install(plan,row,record,p),
                                 lambda:producer.produce(plan,row,p,f.f.base,Mock(side_effect=AssertionError('stale effect')))):
                        with self.assertRaises(ValueError):call()
                    boundary.assert_not_called()
                self.assertEqual(path.read_bytes(),before);self.assertEqual(len(f.calls),4)
                replay,_=f.replay(p)
                with patch('agreement_sources.read_regular',side_effect=AssertionError('live source fallback')):
                    with self.assertRaises(ValueError):verified_row(replay,'CHILD',f.f.base)

    def test_reapproved_plain_context_cannot_reuse_old_confirmed_phase_cache(self):
        f=self.fixture();first=f.measure();path=f.state/'plan-scopes/CHILD.json'
        old=json.loads(path.read_bytes());oldpayload=contract.record_artifact(f.provider(first),old['proposal'])
        # Remove only the installed test wrapper, retaining all confirmed phase
        # receipts: the newly approved source must obtain four distinct effects.
        path.unlink();self.revise(f,'notes')
        second=f.measure();p=f.provider(second)
        new=json.loads(path.read_bytes());payload=contract.record_artifact(p,new['proposal'])
        self.assertNotEqual(oldpayload['source_context_sha256'],payload['source_context_sha256'])
        self.assertNotEqual(oldpayload['discovery_proof'],payload['discovery_proof'])
        self.assertNotEqual(oldpayload['measurement_proof'],payload['measurement_proof'])
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude']*2)
        row,_,_,_=measurement_source(p,'CHILD',f.f.base)
        contract.validate_record(second,row,new,p)
        with self.assertRaisesRegex(ValueError,'canonical source context differs'):
            contract.validate_record(second,row,old,p)

    def test_context_change_during_full_install_verification_refuses_atomic_install(self):
        for key in ('acceptance','notes'):
            with self.subTest(key=key):
                f=self.fixture(install_fixture.ScopeInstallFreshness)
                f.refused_after_full_validation(lambda:self.revise(f,key))

    def test_context_change_during_resume_validation_refuses_cached_success(self):
        for key in ('acceptance','notes'):
            with self.subTest(key=key):
                f=self.fixture(resume_fixture.ScopeResumeFreshness)
                f.resume(lambda:self.revise(f,key))

    def test_rehashed_proposal_cannot_rebind_old_measurement_to_new_canonical_context(self):
        from scope_production.storage import retain
        f=self.fixture();plan=f.measure();p=f.provider(plan)
        wrapper=json.loads((f.state/'plan-scopes/CHILD.json').read_bytes())
        row,_,_,_=measurement_source(p,'CHILD',f.f.base)
        payload=contract.record_artifact(p,wrapper['proposal'])
        changed=dict(row,notes='Another plain source requirement')
        payload['source_context_sha256']=source_context.digest(plan,changed)
        forged=dict(wrapper,proposal=retain(f.state,payload))
        # Even supplying a matching alleged row/digest cannot rewrite the
        # complete canonical context already sealed into the model receipts.
        with self.assertRaisesRegex(ValueError,'scope proof source|canonical source context differs'):
            contract.validate_record(plan,changed,forged,p)
        self.assertEqual(len(f.calls),4)

    def test_context_helper_has_no_field_allowlist_or_derived_metadata_fallback(self):
        plan={'_source_sha256':'a'*64};row={'slice_id':'S','objective':'Task','acceptance':'A','notes':'N','custom':{'nested':['x']}}
        self.assertEqual(source_context.canonical(plan,row)['row'],row)
        initial=source_context.digest(plan,row)
        for key in row:
            changed=copy.deepcopy(row);changed[key]={'changed':True}
            self.assertNotEqual(source_context.digest(plan,changed),initial)
        for key in ('scope_measurement','scope_resolution','scope_resolution_problem','split_children'):
            with self.assertRaisesRegex(ValueError,'pre-scope row'):
                source_context.digest(plan,dict(row,**{key:{}}))
