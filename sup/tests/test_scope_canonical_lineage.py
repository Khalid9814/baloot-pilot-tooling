"""Hosted canonical scope/lineage consumers; no CLI/request/remedy activation."""
import copy
import json
import shutil
import unittest
from unittest.mock import patch
from sup.tests import scope_authority_fixture as fixture
from agreement_producer_parts.task_context import verified_row
from scope_production.contract import sha
import agreement_producer as consumer
import agreement_sources as sources


class CanonicalScope(fixture.AuthorityFixture):
    def test_approved_generated_scope_inputs_consumer_and_replay_keep_all_proof_bytes(self):
        plan=self.measure();row,p,manifest,built=self.build(plan)
        self.assertFalse(plan.get('scope_resolution_problems'))
        self.assertTrue(self.engine(plan,p).generated(row))
        refs={r['source'] for r in manifest['primary_evidence'] if r['source'].startswith('scope-artifact:')}
        self.assertEqual(len(refs),3)
        self.assertNotIn('scope-proof:',json.dumps(manifest))
        self.assertEqual(built['objective_intent'],self.e.child['objective'])
        replay,saved=self.replay(p);shutil.rmtree(self.f.root)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live sources forbidden')):
            actual=verified_row(replay,'CHILD',self.f.base)
            self.assertEqual(actual,row)
            self.assertEqual(consumer.build_inputs(actual,manifest,self.f.base,replay.owner.block,self.primary(replay,'CHILD')),built)
        self.assertTrue(any('/plan-scope-proof-files/' in key for key in replay.inputs))
        saved[str(self.state/'plan-scopes/CHILD.json')]+=b'broken'
        with self.assertRaises(ValueError):verified_row(replay,'CHILD',self.f.base)

    def test_caller_fields_and_missing_or_revoked_approval_cannot_supply_measurement_authority(self):
        plan=self.measure();p=self.provider(plan);row=next(s for s in plan['slices'] if s['slice_id']=='CHILD')
        for change in ({'objective':'caller objective'},{'expected_files':['outside.py']},
                       {'scope_measurement':dict(row['scope_measurement'],evidence_sha256='0'*64)}):
            with self.subTest(change=change):self.assertFalse(self.engine(plan,p).generated(dict(row,**change)))
        for options in (dict(later='no'),dict(reviews=1)):
            self.e.seal(**options)
            with self.subTest(options=options),self.assertRaises(ValueError):verified_row(p,'CHILD',self.f.base)

    def test_tampered_scope_never_becomes_unknown_child_or_valid_inputs(self):
        self.measure();path=self.state/'plan-scopes/CHILD.json';wrapper=json.loads(path.read_bytes())
        member=self.state/'plan-scope-artifacts'/(wrapper['proposal']['evidence_sha256']+'.json')
        member.write_bytes(member.read_bytes()+b' changed')
        result=self.plan();child=next(s for s in result['slices'] if s['slice_id']=='CHILD')
        self.assertIn('scope_resolution_problem',child)
        self.assertNotIn('missing/duplicate slice',child['scope_resolution_problem'])
        with self.assertRaises(ValueError):self.e.generate(sid='CHILD')

    def subdivision(self,parent,sid,order,number):
        child=dict(parent,slice_id=sid,order=order,title='Pure scope partition')
        receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent=parent['slice_id'],objective=parent['objective'],
            children=[child],assents=[dict(agent=a,assent='AGREE') for a in ('Claude','Codex')])
        ref=self.e.save(number,receipt)
        proposal=dict(parent=parent['slice_id'],objective=parent['objective'],children=[child],
            supervisor_receipt=dict(url=ref['evidence_url'],sha256=ref['evidence_sha256']))
        directory=self.state/'plan-splits';directory.mkdir(exist_ok=True)
        (directory/(sid+'.json')).write_text(json.dumps(proposal))
        return child

    def test_nested_measured_generated_pure_parent_uses_fixed_point_and_current_approval(self):
        plan=self.measure();parent=next(s for s in plan['slices'] if s['slice_id']=='CHILD')
        middle=self.subdivision(parent,'ZZ-PART',1.0011,66)
        leaf=self.subdivision(middle,'AA-LEAF',1.0012,67)
        plan=self.plan();p=self.provider(plan)
        actual=next(s for s in plan['slices'] if s['slice_id']=='AA-LEAF')
        self.assertEqual(actual,leaf);self.assertFalse(plan.get('scope_resolution_problems'))
        self.assertTrue(self.engine(plan,p).generated(actual));self.assertTrue(p.pure_split(actual))
        self.assertFalse((self.state/'plan-scopes/AA-LEAF.json').exists())
        row,p,manifest,built=self.build(plan,'AA-LEAF')
        replay,_=self.replay(p);shutil.rmtree(self.f.root)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live source read')):
            self.assertEqual(verified_row(replay,'AA-LEAF',self.f.base),row)
            self.assertEqual(consumer.build_inputs(row,manifest,self.f.base,replay.owner.block,self.primary(replay,'AA-LEAF')),built)

    def test_orphan_parent_and_unknown_scope_both_remain_reported(self):
        parent=copy.deepcopy(self.e.child);parent['slice_id']='MISSING'
        self.subdivision(parent,'ORPHAN',1.01,68)
        directory=self.state/'plan-scopes';directory.mkdir()
        (directory/'UNKNOWN.json').write_text('{broken')
        with self.assertRaisesRegex(ValueError,'no parent/children.*UNKNOWN'):self.plan()

    def test_scoped_root_deferral_then_pure_preserves_the_final_acceptance_authority(self):
        f=self.f
        f.row.update(kind='PR',expected_files_open=['the detector test'],depends_on=['DEFERRED'])
        f.plan['slices'] += [dict(slice_id='DEFERRED',order=2,kind='CHECK',objective='Deferred source'),
                             dict(slice_id='OWN',order=3,kind='OWNER',objective='Owner deferral')]
        f.plan['deferral_sets']={'OWN':dict(deferred=['DEFERRED'],boundary_edges=[['S1','DEFERRED']])}
        f.save_plan();self.e.ledger([]);(f.root/'plan-completions.tsv').unlink()
        payload=dict(kind='DEFERRAL_AMENDMENT',owner='OWN',source_sha256=f.digest,edges=[['S1','DEFERRED']],
            acceptance={'S1':dict(before=f.row['acceptance'],after='Reviewed replacement acceptance')},
            author=dict(agent='supervisor',instance='amendment author'))
        ref=self.e.reviewed(payload,'plan-amendments','OWN')
        block='- 2026-11-12T00:00:03Z OWNER chat OWN Question: «Approve deferral amendment OWN sha256='+ref['evidence_sha256']+'?» Answer verbatim: «yes»'
        self.e.ledger([block]);self.e.wrapper['owner']=dict(evidence_url='ledger:2026-11-12T00:00:03Z',evidence_sha256=sha(block.encode()))
        self.e.wrapper_path.write_text(json.dumps(self.e.wrapper))
        self.measure('S1')
        plan=self.plan();parent=next(s for s in plan['slices'] if s['slice_id']=='S1')
        self.assertEqual(parent['acceptance'],'Reviewed replacement acceptance');self.assertEqual(parent['depends_on'],[])
        child=self.subdivision(parent,'PART',1.001,69)
        plan=self.plan();p=self.provider(plan)
        self.assertEqual(next(s for s in plan['slices'] if s['slice_id']=='PART'),child)
        self.assertTrue(p.pure_split(child))
        row,p,manifest,built=self.build(plan,'PART')
        self.assertEqual(built['objective_intent'],f.row['objective'])
        self.assertTrue(any('Reviewed replacement acceptance' in r.get('verbatim','') for r in manifest['primary_evidence']))

    def test_measurement_after_amendment_uses_its_new_required_source_citation(self):
        f=self.f
        f.row.update(kind='PR',expected_files_open=['the detector test'],depends_on=['PRE'])
        f.plan['slices'] += [dict(slice_id='PRE',order=2,kind='CHECK',objective='Deferred source'),
                             dict(slice_id='OWN',order=3,kind='OWNER',objective='Owner deferral')]
        f.plan['deferral_sets']={'OWN':dict(deferred=['PRE'],boundary_edges=[['S1','PRE']])}
        f.files['docs/acceptance.md']='The reviewed acceptance requires the existing detector test.\n'
        f.save_plan();self.e.ledger([]);(f.root/'plan-completions.tsv').unlink()
        payload=dict(kind='DEFERRAL_AMENDMENT',owner='OWN',source_sha256=f.digest,edges=[['S1','PRE']],
            acceptance={'S1':dict(before=f.row['acceptance'],after='Pass the requirement in repo:docs/acceptance.md')},
            author=dict(agent='supervisor',instance='amendment author'))
        ref=self.e.reviewed(payload,'plan-amendments','OWN')
        block='- 2026-11-12T00:00:03Z OWNER chat OWN Question: «Approve deferral amendment OWN sha256='+ref['evidence_sha256']+'?» Answer verbatim: «yes»'
        self.e.ledger([block]);self.e.wrapper['owner']=dict(evidence_url='ledger:2026-11-12T00:00:03Z',evidence_sha256=sha(block.encode()))
        self.e.wrapper_path.write_text(json.dumps(self.e.wrapper))
        plan=self.measure('S1');row=next(s for s in plan['slices'] if s['slice_id']=='S1')
        self.assertFalse(plan.get('scope_resolution_problems'))
        self.assertEqual(row['acceptance'],payload['acceptance']['S1']['after'])
        wrapper=json.loads((self.state/'plan-scopes/S1.json').read_bytes())
        from scope_production.contract import record_artifact
        measured=record_artifact(self.provider(plan),wrapper['proposal'])
        self.assertTrue(any(r['source'].endswith('/docs/acceptance.md') for r in measured['primary_sources']))
        child=self.subdivision(row,'PART',1.001,70)
        again=self.plan();self.assertTrue(self.provider(again).pure_split(child))
