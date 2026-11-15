"""Hosted exact current source checks around effects, proof reuse and recovery."""
from scope_production.source_context import canonical,digest
import copy
import json
import os
from unittest.mock import patch
from sup.tests import scope_authority_fixture as fixture
from scope_production import authority,contract,provenance,proofs
from scope_production.adapters import Models
from scope_production.admission import lease
from agreement_producer_parts.task_context import measurement_source


class ScopePhaseAuthority(fixture.AuthorityFixture):
    def current_request(self,provider):
        row,plan,view,_=measurement_source(provider,'CHILD',self.f.base)
        return dict(slice_id='CHILD',objective=row['objective'],source_sha256=plan['_source_sha256'],
            source_context=canonical(plan,row),source_context_sha256=digest(plan,row),base=self.f.base,
            original_expected_files=row['expected_files'],open_entries=contract.open_entries(row),owner_scope=None,
            primary_sources=provenance.snapshot(row,view,self.f.base))

    def prepare(self,provider):
        (self.state/'load-level').write_text('LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=1000\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')
        subject=self.current_request(provider)
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'),lease(self.state,'CHILD') as descriptor,patch('time.time',return_value=1000):
            model=Models(state=self.state,provider=provider,reservation_fd=descriptor,admission_root=self.state)
            raw=model.prepare('Codex','discover',subject)
            yield model,raw

    def test_owner_revocation_after_prepare_refuses_execute_and_recovery_before_boundary(self):
        import contextlib
        provider=self.provider(self.plan())
        with contextlib.contextmanager(self.prepare)(provider) as (model,raw):
            self.e.seal(later='no')
            with patch('isolate_parts.scope_runner.invoke') as boundary:
                with self.assertRaises(ValueError):model.execute(raw,model.reservation_fd)
                with self.assertRaises(ValueError):model.recover(raw)
                boundary.assert_not_called()

    def test_current_approved_citation_change_refuses_stale_phase_before_effect(self):
        import contextlib
        # A child can be re-approved with the same identity/basic scope but a
        # newly required source reference. Old request bodies are still stale.
        provider=self.provider(self.plan())
        with contextlib.contextmanager(self.prepare)(provider) as (model,raw):
            self.f.files['docs/new-context.md']='Newly approved detector context.\n'
            self.e.child['notes']='Read repo:docs/new-context.md before measuring.'
            self.e.seal()
            with patch('isolate_parts.scope_runner.invoke') as boundary:
                with self.assertRaisesRegex(ValueError,'primary sources differ'):model.execute(raw,model.reservation_fd)
                with self.assertRaisesRegex(ValueError,'primary sources differ'):model.recover(raw)
                boundary.assert_not_called()

    def test_primary_source_bytes_change_even_with_identical_approved_fields(self):
        self.e.child['notes']='Read tasks:source-context.md before measuring.'
        (self.f.root/'source-context.md').write_text('First approved context snapshot.\n')
        self.e.seal();provider=self.provider(self.plan());request=self.current_request(provider)
        authority.phase(provider,'discover',request)
        (self.f.root/'source-context.md').write_text('Changed task context bytes.\n')
        with self.assertRaisesRegex(ValueError,'primary sources differ'):authority.phase(provider,'measure',request)

    def test_review_checks_both_current_descriptors_and_exact_primary_bodies(self):
        self.e.child['notes']='Read repo:docs/source.md before measuring.';self.e.seal()
        provider=self.provider(self.plan());request=self.current_request(provider)
        proposal=dict(request,primary_sources=provenance.descriptors(request['primary_sources']))
        review=dict(proposal=proposal,primary_sources=request['primary_sources'],source_context=request['source_context'])
        authority.phase(provider,'review-codex',review)
        changed=copy.deepcopy(review)
        next(iter(changed['primary_sources'].values()))['text']='forged review context'
        with self.assertRaisesRegex(ValueError,'source bytes differ'):authority.phase(provider,'review-codex',changed)
        changed=copy.deepcopy(review);changed['proposal']['primary_sources']=[]
        with self.assertRaisesRegex(ValueError,'primary sources differ'):authority.phase(provider,'review-claude',changed)

    def catalog(self,provider):
        record=json.loads((self.state/'plan-scopes/CHILD.json').read_bytes())
        payload=contract.record_artifact(provider,record['proposal'])
        reviews=[contract.record_artifact(provider,ref) for ref in record['reviews']]
        refs=[payload['discovery_proof'],payload['measurement_proof'],*[r['proof'] for r in reviews]]
        path=self.state/'catalog.json';path.write_text(json.dumps(dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=refs)))
        first=proofs.consume(provider,refs[0]);return path,first

    def test_catalog_preparation_and_cached_consumption_cannot_outlive_current_approval(self):
        provider=self.provider(self.measure());path,first=self.catalog(provider)
        model=Models(state=self.state,provider=provider,proof_catalog=path,codex_model='fake-Codex',claude_model='fake-Claude')
        request=first['envelope']['request'];raw=model.prepare('Codex','discover',request)
        self.e.seal(later='no')
        with patch('isolate_parts.scope_runner.invoke') as boundary:
            with self.assertRaises(ValueError):model.prepare('Codex','discover',request)
            with self.assertRaises(ValueError):model.consume(first['proof'],raw)
            with self.assertRaises(ValueError):model.execute(raw,None)
            boundary.assert_not_called()

    def test_current_approval_is_checked_again_after_full_proof_consumption(self):
        provider=self.provider(self.measure());path,first=self.catalog(provider)
        model=Models(state=self.state,provider=provider,proof_catalog=path,codex_model='fake-Codex',claude_model='fake-Claude')
        raw=model.prepare('Codex','discover',first['envelope']['request'])
        from scope_production import adapters
        original=adapters.consume
        def revoke_after_full_verification(*args,**kwargs):
            result=original(*args,**kwargs);self.e.seal(later='no');return result
        with patch.object(adapters,'consume',side_effect=revoke_after_full_verification),self.assertRaises(ValueError):
            model.consume(first['proof'],raw)

    def test_semantic_refusal_cannot_be_retried_by_model_or_generation_change(self):
        from sup.tests.scope_transaction_fixture import FixtureEffects
        from scope_production.producer import produce
        plan=self.plan();provider=self.provider(plan)
        row,_,_,_=measurement_source(provider,'CHILD',self.f.base)
        def reject(agent,stage,request):
            result=self.model(agent,stage,request)
            if stage=='review-codex':result['answer']=dict(outcome='FAIL',findings=['missing source obligation'],reason='Source coverage refused')
            return result
        effects=FixtureEffects(provider,reject)
        with self.assertRaisesRegex(ValueError,'semantic review refusal retained'):
            produce(plan,row,provider,self.f.base,effects)
        self.assertEqual(self.calls,['discover','measure','review-codex'])
        effects.models['Codex']='different-model'
        with self.assertRaisesRegex(ValueError,'phase input/model changed'):
            produce(plan,row,provider,self.f.base,effects)
        effects.models['Codex']='fake-Codex';effects.generation='f'*64
        with self.assertRaisesRegex(ValueError,'semantic review refusal retained'):
            produce(plan,row,provider,self.f.base,effects)
        self.assertEqual(self.calls,['discover','measure','review-codex'])
