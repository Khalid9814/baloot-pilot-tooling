"""Future hosted regressions for generic lineage, before scope-production wiring.

Prepared statically; not executed. Uses existing public Completion/Provider APIs.
The fixture's MINI owner chain, reviews, and supervisor receipts are real verifier
inputs. Nothing here invokes a model or grants authority from caller JSON.
"""
import copy
import json
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_effective_inputs as effective_fixture
from agreement_producer_parts.input_context import bind
from plan_completion import Completion, identity_ids
from plan_evidence import Provider
from plan_overlays import load_effective
from plan_records import read_records
import agreement_sources as sources


class GeneratedLineage(unittest.TestCase):
    def fixture(self):
        value=effective_fixture.EffectiveInputs(); value.setUp(); self.addCleanup(value.doCleanups)
        return value

    def engine(self, f):
        path=f.f.root/sources.V53_FILE
        context=dict(plan=path,completions=f.f.root/'plan-completions.tsv')
        plan=load_effective(path,f.state,f.f.root,context['completions'],context=context)
        provider=bind(Provider(plan,f.state,f.f.root,merged=[],open_prs=[]),f.f.root,context=context)
        provider.queue_tasks=lambda:{}
        records=read_records(provider.file(context['completions']).decode(),identity_ids(plan,provider))
        return Completion(plan,records,provider)

    def split(self, f):
        parent=copy.deepcopy(f.child)
        leaf=dict(copy.deepcopy(parent),slice_id='LEAF',order=1.0011)
        path,proposal,receipt=f.subdivide(parent,leaf)
        return parent,leaf,path,proposal,receipt

    def test_pure_descendant_retains_generator_without_claiming_bundle_membership(self):
        f=self.fixture();parent,leaf,*_=self.split(f)
        engine=self.engine(f)
        self.assertNotIn(leaf,f.payload['slices'])
        self.assertEqual(leaf['generated_by'],parent['generated_by'])
        self.assertTrue(engine.generated(engine.slices['LEAF']))

    def test_mini_parent_aggregate_needs_real_partition_and_keeps_original_identity(self):
        f=self.fixture();parent,leaf,path,proposal,_=self.split(f)
        engine=self.engine(f);aggregate=engine.slices['CHILD']
        self.assertEqual(aggregate['split_children'],['LEAF'])
        self.assertTrue(engine.generated(aggregate))
        forged=dict(aggregate,split_children=['CALLER-CHILD'])
        self.assertFalse(engine.generated(forged))
        proposal['supervisor_receipt']['sha256']='0'*64
        path.write_text(json.dumps(proposal))
        fresh=bind(Provider(engine.plan,f.state,f.f.root,merged=[],open_prs=[]),f.f.root)
        self.assertFalse(Completion(engine.plan,engine.records,fresh).generated(aggregate))

    def test_nested_pure_ancestry_is_independent_of_sorted_inventory_order(self):
        f=self.fixture();parent=copy.deepcopy(f.child)
        mid=dict(copy.deepcopy(parent),slice_id='Z-MID',order=1.0011)
        leaf=dict(copy.deepcopy(mid),slice_id='A-LEAF',order=1.0012)
        f.subdivide(parent,mid,number=90);f.subdivide(mid,leaf,number=91)
        engine=self.engine(f)
        for sid in ('CHILD','Z-MID','A-LEAF'):
            with self.subTest(sid=sid):self.assertTrue(engine.generated(engine.slices[sid]))

    def test_current_mini_owner_revocation_refuses_pure_descendant_and_aggregate(self):
        f=self.fixture();self.split(f);engine=self.engine(f)
        # Retain the old effective plan deliberately; current ledger authority
        # must still be consulted, not a cached success attached to that plan.
        f.seal(later='no')
        fresh=bind(Provider(engine.plan,f.state,f.f.root,merged=[],open_prs=[]),f.f.root)
        current=Completion(engine.plan,engine.records,fresh)
        for sid in ('CHILD','LEAF'):
            with self.subTest(sid=sid):self.assertFalse(current.generated(current.slices[sid]))

    def test_receipt_and_objective_drift_cannot_create_pure_fallback(self):
        f=self.fixture();_,_,path,proposal,_=self.split(f);engine=self.engine(f)
        row=engine.slices['LEAF']
        self.assertFalse(engine.generated(dict(row,objective='Caller replacement objective')))
        proposal['supervisor_receipt']['sha256']='0'*64;path.write_text(json.dumps(proposal))
        fresh=bind(Provider(engine.plan,f.state,f.f.root,merged=[],open_prs=[]),f.f.root)
        self.assertFalse(Completion(engine.plan,engine.records,fresh).generated(row))

    def test_same_id_mini_mutation_is_not_reinterpreted_as_pure_origin(self):
        f=self.fixture();engine=self.engine(f)
        forged=dict(engine.slices['CHILD'],expected_files=['docs/caller.md'])
        self.assertFalse(engine.generated(forged))
        self.assertFalse(engine.generated(dict(engine.slices['CHILD'],scope_measurement={'base':f.f.base})))

    def test_existing_scope_resolution_uses_full_hash_and_two_review_verifier(self):
        from plan_scope_resolution import apply_scopes
        f=self.fixture();engine=self.engine(f)
        payload=dict(kind='SCOPE_RESOLUTION',slice_id='CHILD',objective=f.child['objective'],
                     source_sha256=f.f.digest,base=f.f.base,packet_sha256='d'*64,
                     expected_files=['docs/resolved.md'],author=dict(agent='supervisor',instance='scope author'))
        proposal=f.save(70,payload);reviews=[]
        for number,agent in ((71,'Claude'),(72,'Codex')):
            reviews.append(f.save(number,dict(slice_id='CHILD',sha256=proposal['evidence_sha256'],
                head=f.f.base,objective=f.child['objective'],outcome='PASS',
                reviewer=dict(agent=agent,model=agent,instance=agent+' scope review'))))
        directory=f.state/'plan-scopes';directory.mkdir()
        path=directory/'CHILD.json';wrapper=dict(proposal=proposal,reviews=reviews)
        path.write_text(json.dumps(wrapper))
        effective=apply_scopes(engine.plan,engine.provider)
        engine.provider.plan=effective;engine.provider.owner.plan=effective
        current=Completion(effective,engine.records,engine.provider)
        self.assertEqual(current.slices['CHILD']['expected_files'],['docs/resolved.md'])
        self.assertTrue(current.generated(current.slices['CHILD']))
        self.assertFalse(current.generated(dict(current.slices['CHILD'],expected_files=['docs/caller.md'])))
        wrapper['reviews']=reviews[:1];path.write_text(json.dumps(wrapper))
        self.assertFalse(current.generated(current.slices['CHILD']))

    def test_same_engine_with_cached_artifacts_rechecks_current_owner_after_revocation(self):
        from plan_evidence_parts.sources import SourcesMethods
        import plan_evidence
        f=self.fixture();self.split(f);engine=self.engine(f)
        provider=engine.provider;owner=provider.owner
        # The fixture replaces Provider.read globally. Use the actual comment
        # transport here and pin its already-fetched envelopes in the API memo.
        for url,raw in f.artifacts.items():
            number=int(url.rsplit('-',1)[1])
            provider.memo['github:issues/comments/'+str(number)]=dict(
                id=number,body=raw.decode(),html_url=url,
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
                updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'))
        provider.read=lambda url:SourcesMethods.read(provider,url,_module_context=vars(plan_evidence))
        cached=copy.deepcopy(provider.memo)
        with patch.object(provider,'api_page',side_effect=AssertionError('uncached artifact fetch')) as fetch:
            for sid in ('CHILD','LEAF'):
                with self.subTest(stage='before',sid=sid):self.assertTrue(engine.generated(engine.slices[sid]))
            f.seal(later='no')
            self.assertIs(engine.provider,provider);self.assertIs(provider.owner,owner)
            for sid in ('CHILD','LEAF'):
                with self.subTest(stage='revoked',sid=sid):
                    self.assertFalse(engine.generated(engine.slices[sid]))
                    self.assertIn('superseded',engine.problems[sid])
            self.assertEqual(provider.memo,cached)
            fetch.assert_not_called()

    def test_aggregate_refuses_partition_against_a_different_provider_parent(self):
        f=self.fixture();parent,leaf,*_=self.split(f);engine=self.engine(f)
        aggregate=engine.slices['CHILD']
        self.assertTrue(engine.generated(aggregate))
        changed_parent=dict(copy.deepcopy(parent),expected_files=['docs/other.md'])
        changed_leaf=dict(copy.deepcopy(leaf),expected_files=['docs/other.md'])
        f.subdivide(changed_parent,changed_leaf)
        engine.provider.plan=copy.deepcopy(engine.plan)
        actual=next(row for row in engine.provider.plan['slices'] if row['slice_id']=='CHILD')
        actual['expected_files']=['docs/other.md']
        self.assertEqual(aggregate['expected_files'],parent['expected_files'])
        self.assertNotEqual(actual,aggregate)
        # This receipt is valid under the substituted provider parent; it is
        # specifically invalid as proof for the original MINI parent in engine.
        self.assertTrue(engine.provider.pure_split(changed_leaf))
        with patch.object(engine.provider,'pure_split',wraps=engine.provider.pure_split) as split:
            self.assertFalse(engine.generated(aggregate))
            self.assertIn('aggregate verifier parent differs',engine.problems['CHILD'])
            split.assert_not_called()


if __name__=='__main__':unittest.main()
