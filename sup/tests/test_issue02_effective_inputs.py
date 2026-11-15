"""A1-18: source manifests for reviewed children, with real owner verification."""
import copy
import csv
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from sup.tests import test_agreement_inputs as fixture
from sup.tests import test_owner_ledger_chain as chain_fixture
import agreement_inputs as ai
import agreement_producer as producer
import agreement_sources as sources
from plan_evidence import Provider
from plan_owner import CHAIN, Owner
from plan_records import COLUMNS, sha


class EffectiveInputs(unittest.TestCase):
    def setUp(self):
        self.f = fixture.AgreementInputs(); self.f.setUp(); self.addCleanup(self.f.doCleanups)
        f = self.f
        self.state = f.root/'state'; self.state.mkdir()
        self.seed = chain_fixture.OwnerChain(); self.seed.setUp()
        f.row.update(order=1, kind='CHECK', expected_files=['docs/original.md'])
        f.plan.update(self.seed.plan)
        f.save_plan()
        self.child = dict(slice_id='CHILD', order=1.001, kind='PR', generated_by='S1',
                          objective='Repair the verified dynamic workload cause.',
                          expected_files=['docs/original.md'], packet_state='TO_WRITE', depends_on=[])
        self.artifacts = {}
        reader = patch.object(Provider, 'read', lambda provider, url: self.artifacts[url])
        reader.start(); self.addCleanup(reader.stop)
        no_queue = patch.object(Provider, 'queue_inventory', side_effect=AssertionError('candidate packet read'))
        no_queue.start(); self.addCleanup(no_queue.stop)
        # Explicit tasks must win over an unrelated installed evidence directory.
        env = patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(f.root/'wrong-tasks'),
                                     'OWNER_CHAIN_CHECKPOINT': str(f.root/'owner-answers.chain.tsv.checkpoint.json')})
        env.start(); self.addCleanup(env.stop)
        self.seal()

    def save(self, name, value):
        url = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'+str(name)
        raw = json.dumps(value, sort_keys=True).encode()
        self.artifacts[url] = raw
        return dict(evidence_url=url, evidence_sha256=sha(raw))

    def ledger(self, extra):
        self.extra = list(extra)
        f = self.f
        # Keep the historical root approval at its exact adopted line anchor.
        ledger = self.seed.ledger+'\n'*16+f.approval+'\n'+''.join(b+'\n' for b in extra)
        rows = CHAIN.inventory(ledger, f.plan)
        chain = CHAIN.encode(rows)
        (f.root/'claude-ledger.md').write_text(ledger)
        (f.root/'owner-answers.chain.tsv').write_text(chain)
        CHAIN.record_checkpoint(f.root/'owner-answers.chain.tsv.checkpoint.json', rows[-1][3], 'chat:offline-effective-inputs')
        self.owner = Owner(f.plan, (f.root/'claude-ledger.md').read_text,
                           (f.root/'owner-answers.chain.tsv').read_text, state=self.state)

    def seal(self, answer='yes', question=None, later=None, scope=None, scope_answer='yes', reviews=2):
        bundle = [self.child]
        digest = sha(json.dumps(bundle, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode())
        question = question or f'Approve mini-replan S1 sha256={digest}?'
        block = f'- 2026-11-12T00:00:00Z OWNER chat S1 Question: «{question}» Answer verbatim: «{answer}»'
        extra = [block]
        if later:
            extra.append(f'- 2026-11-12T00:00:01Z OWNER chat S1 Question: «{question}» Answer verbatim: «{later}»')
        if scope is not None:
            extra.append('- 2026-11-12T00:00:02Z OWNER chat PLAN-SCOPE CHILD Question: «Approve plan scope for CHILD EXPECTED_FILES: '+
                         json.dumps(scope)+'?» Answer verbatim: «'+scope_answer+'»')
        self.ledger(extra)
        approved = dict(evidence_url='ledger:2026-11-12T00:00:00Z', evidence_sha256=sha(block.encode()))
        refs = []
        for n, agent in enumerate(('Claude', 'Codex')[:reviews], 1):
            refs.append(self.save(n, dict(slice_id='S1', sha256=digest, outcome='PASS',
                                         reviewer=dict(agent=agent, model=agent, instance=agent+' review'))))
        self.payload = dict(slices=bundle, digest=digest, owner=approved, reviews=refs,
                            author=dict(agent='supervisor', instance='supervisor author'))
        self.publish_completion()

    def publish_completion(self):
        reference = self.save(3, self.payload)
        row = dict(row_id='mini-1', slice_id='S1', kind='MINI-REPLAN-APPROVED', attempt='1',
                   supersedes='-', utc_date='2026-11-12T01:00:00Z', outcome='PASS', who='supervisor', **reference)
        stream = io.StringIO(); writer = csv.writer(stream, delimiter='\t', lineterminator='\n')
        writer.writerow(COLUMNS); writer.writerow([row[k] for k in COLUMNS])
        (self.f.root/'plan-completions.tsv').write_text(stream.getvalue())

    def generate(self, sid='CHILD', **kwargs):
        return ai.generate(sid, tasks=self.f.root, repo=self.f.root, base=self.f.base,
                           state=self.state, **kwargs)

    def saved(self):
        return json.loads((self.f.root/'agreement-inputs/CHILD.json').read_text())

    def consume(self, inputs):
        def primary(source, digest=None):
            if source.startswith('ledger:'): return self.owner.block(source)
            if source.startswith('https://github.com/'): return self.artifacts[source].decode()
            if source.startswith('repo:'): return self.f.files[source[5:]]
            if source.startswith('tasks:'):
                return sources.verified(sources.read_regular(self.f.root, sources.tasks_path(source)), digest)
            return sources.primary_special(source, digest)
        return producer.build_inputs(self.child, inputs, self.f.base, self.owner.block, primary)

    def chosen(self, sid):
        from plan_overlays import load_effective
        with patch.dict(os.environ, {'PILOT_EVIDENCE_TASKS': str(self.f.root)}), patch.object(Provider, 'queue_tasks', return_value={}):
            plan = load_effective(self.f.root/sources.V53_FILE, self.state, self.f.root, self.f.root/'plan-completions.tsv')
        return next(row for row in plan['slices'] if row['slice_id'] == sid)

    def reviewed(self, payload, kind, sid, base=None):
        proposal = self.save(10, payload); reviews = []
        for n, agent in enumerate(('Claude', 'Codex'), 20):
            value = dict(slice_id=sid, sha256=proposal['evidence_sha256'], outcome='PASS',
                         reviewer=dict(agent=agent, model=agent, instance=agent+' overlay review'))
            if base is not None: value.update(head=base, objective=self.f.row['objective'])
            reviews.append(self.save(n, value))
        directory = self.state/kind; directory.mkdir(exist_ok=True)
        self.wrapper = dict(proposal=proposal, reviews=reviews)
        self.wrapper_path = directory/(sid+'.json')
        self.wrapper_path.write_text(json.dumps(self.wrapper))
        return proposal

    def test_scope_overlay_bootstrap_matches_chooser_and_requires_exact_base_and_reviews(self):
        f = self.f
        payload = dict(kind='SCOPE_RESOLUTION', slice_id='S1', objective=f.row['objective'],
                       source_sha256=f.digest, base=f.base, packet_sha256='d'*64,
                       expected_files=['docs/resolved.md'], author=dict(agent='supervisor', instance='scope author'))
        self.reviewed(payload, 'plan-scopes', 'S1', f.base)
        chosen = self.chosen('S1')
        self.assertEqual(chosen['expected_files'], ['docs/resolved.md'])
        self.generate(sid='S1')
        path = f.root/'agreement-inputs/S1.json'; value = json.loads(path.read_text())
        self.assertTrue(any('docs/resolved.md' in row.get('verbatim', '') for row in value['primary_evidence']))
        previous = self.child; self.child = chosen; self.consume(value); self.child = previous
        self.assertEqual((f.root/sources.V53_FILE).read_bytes(), f.raw)
        path.unlink()
        payload['base'] = 'c'*40; self.reviewed(payload, 'plan-scopes', 'S1', 'c'*40)
        with self.assertRaisesRegex(ValueError, 'measured base differs'): self.generate(sid='S1')
        payload['base'] = f.base; self.reviewed(payload, 'plan-scopes', 'S1', f.base)
        payload['expected_files'] = ['docs/unapproved.md']
        self.wrapper['proposal'] = self.save(10, payload)
        self.wrapper_path.write_text(json.dumps(self.wrapper))
        self.assertIn('scope_resolution_problem', self.chosen('S1'))
        with self.assertRaisesRegex(ValueError, 'scope resolution'): self.generate(sid='S1')

    def test_deferral_acceptance_bootstrap_carries_only_verified_overlay_receipts(self):
        f = self.f
        f.plan['slices'] += [dict(slice_id='PRE', order=2, kind='CHECK', objective='Prerequisite'),
                             dict(slice_id='OWN', order=3, kind='OWNER', objective='Owner deferral')]
        f.plan['deferral_sets'] = {'OWN': dict(deferred=['PRE'], edges_cut_by_owner_mini_replan=[['S1', 'PRE']])}
        f.save_plan(); self.seal()
        payload = dict(kind='DEFERRAL_AMENDMENT', source_sha256=f.digest, owner='OWN', edges=[['S1', 'PRE']],
                       acceptance={'S1': dict(before=f.row['acceptance'], after='Reviewed replacement acceptance')},
                       author=dict(agent='supervisor', instance='amendment author'))
        ref = self.reviewed(payload, 'plan-amendments', 'OWN')
        question = 'Approve deferral amendment OWN sha256='+ref['evidence_sha256']+'?'
        block = '- 2026-11-12T00:00:03Z OWNER chat OWN Question: «'+question+'» Answer verbatim: «yes»'
        self.ledger(self.extra+[block])
        self.wrapper['owner'] = dict(evidence_url='ledger:2026-11-12T00:00:03Z', evidence_sha256=sha(block.encode()))
        self.wrapper_path.write_text(json.dumps(self.wrapper))
        chosen = self.chosen('S1')
        self.assertEqual(chosen['acceptance'], 'Reviewed replacement acceptance')
        self.assertEqual(chosen['depends_on'], [])
        self.generate(sid='S1')
        path = f.root/'agreement-inputs/S1.json'; value = json.loads(path.read_text())
        self.assertTrue(any('Reviewed replacement acceptance' in row.get('verbatim', '') for row in value['primary_evidence']))
        self.assertTrue(any(question in row.get('verbatim', '') for row in value['owner_instructions']))
        self.assertIn(dict(source='tasks:'+sources.V53_FILE, sha256=f.digest), value['primary_evidence'])
        previous = self.child; self.child = chosen; self.consume(value); self.child = previous
        # Removing an accepted overlay retires its generated projection even
        # when this is the first refresh after absent-only generation.
        accepted_wrapper = self.wrapper_path.read_bytes(); self.wrapper_path.unlink()
        self.generate(sid='S1', refresh=True)
        self.assertNotIn('Reviewed replacement acceptance', path.read_text())
        self.wrapper_path.write_bytes(accepted_wrapper)
        path.unlink()
        payload['acceptance']['S1']['after'] = 'Unapproved replacement'
        self.wrapper['proposal'] = self.save(10, payload); self.wrapper_path.write_text(json.dumps(self.wrapper))
        self.assertEqual(self.chosen('S1')['acceptance'], f.row['acceptance'])
        self.generate(sid='S1')
        self.assertNotIn('Unapproved replacement', path.read_text())

    def test_artifact_source_preserves_pinned_blob_identity_and_rejects_unsafe_urls(self):
        calls = []
        def blob(commit, path): calls.append((commit, path)); return 'reviewed receipt'
        def comment(number): return dict(issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
                                         id=number,html_url=prefix+'issues/1527#issuecomment-'+str(number),
                                         updated_at='2026-11-12T00:00:00Z',user=dict(login='fixture'),body='receipt')
        prefix = 'https://github.com/Khalid9814/baloot-platform/'
        self.assertEqual(sources.artifact_source(prefix+'blob/'+'a'*40+'/docs/proof.json', blob, comment), 'reviewed receipt')
        self.assertEqual(calls, [('a'*40, 'docs/proof.json')])
        for url in (prefix+'blob/main/docs/proof.json', prefix+'blob/'+'a'*40+'/../proof.json',
                    prefix+'blob/'+'a'*40+'/docs/proof.json?raw=1',
                    prefix+'issues/99#issuecomment-1', prefix.replace('github.com/', 'github.com.evil/')+'issues/1527#issuecomment-1'):
            with self.subTest(url=url), self.assertRaises(ValueError): sources.artifact_source(url, blob, comment)

    def test_approved_child_with_owner_scope_generates_consumable_manifest_without_packet(self):
        self.seal(scope=['docs/approved.md'])
        (self.state/'plan-packets').mkdir()
        (self.state/'plan-packets/CHILD.md').write_text('OBJECTIVE: forged\nEXPECTED_FILES: rogue.py\n')
        before = (self.f.root/sources.V53_FILE).read_bytes()
        self.assertEqual(self.chosen('CHILD'), self.child)
        result = self.generate()
        self.assertEqual(result['status'], 'created')
        self.assertEqual(result['open_questions'], [])
        inputs = self.saved(); built = self.consume(inputs)
        self.assertEqual(built['objective_intent'], self.child['objective'])
        self.assertTrue(any('Approve mini-replan S1 sha256=' in r.get('verbatim', '') for r in inputs['primary_evidence']))
        self.assertTrue(any('PLAN-SCOPE CHILD' in r.get('verbatim', '') for r in inputs['owner_instructions']))
        self.assertFalse(any(r['source'] == 'tasks:'+sources.V53_FILE for r in inputs['primary_evidence']))
        self.assertNotIn('rogue.py', json.dumps(inputs))
        self.assertTrue(any(r['source'] == ai.APPROVAL and self.f.digest in r.get('verbatim', '') for r in inputs['primary_evidence']))
        self.assertEqual((self.f.root/sources.V53_FILE).read_bytes(), before)

    def test_refresh_dynamic_identity_retains_history_and_additions(self):
        self.generate(refresh=True)
        target = self.f.root/'agreement-inputs/CHILD.json'
        value = self.saved(); value['open_questions'].append('Retained owner decision gap')
        target.write_text(json.dumps(value)); before = target.read_bytes()
        result = self.generate(refresh=True)
        self.assertEqual(Path(result['archive']).read_bytes(), before)
        self.assertIn('Retained owner decision gap', self.saved()['open_questions'])
        self.consume(self.saved())
        stable = target.read_bytes(); self.generate(refresh=True)
        self.assertEqual(target.read_bytes(), stable)

    def test_unapproved_root_edit_never_inherits_child_authority(self):
        path = self.f.root/sources.V53_FILE
        path.write_bytes(path.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError, 'sha256 mismatch'): self.generate()
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())

    def test_child_edit_even_with_updated_artifact_hash_needs_new_owner_digest(self):
        self.child['objective'] = 'Unapproved changed objective'
        self.publish_completion()  # The old owner and review digest remain unchanged.
        with self.assertRaisesRegex(ValueError, 'unapproved/edited'): self.generate()
        with self.assertRaisesRegex(ValueError, 'unapproved/edited'): self.chosen('CHILD')

    def test_missing_independent_review_refuses_child(self):
        self.seal(reviews=1)
        with self.assertRaisesRegex(ValueError, 'unapproved/edited'): self.generate()

    def test_owner_mismatch_revocation_and_missing_checkpoint_refuse(self):
        for options in ({'answer': 'no'}, {'later': 'no'},
                        {'question': 'Approve mini-replan OTHER sha256='+'a'*64+'?'},
                        {'question': 'Approve mini-replan S1 sha256='+'a'*64+'?'}):
            with self.subTest(options=options):
                self.seal(**options)
                with self.assertRaises(ValueError): self.generate(owner=self.f.owner)
        self.seal()
        (self.f.root/'owner-answers.chain.tsv.checkpoint.json').unlink()
        with self.assertRaises(ValueError): self.generate(owner=self.f.owner)

    def test_negative_scope_and_wrong_measured_base_do_not_create_manifest(self):
        self.seal(scope=['docs/approved.md'], scope_answer='no')
        with self.assertRaisesRegex(ValueError, 'scope refused'): self.generate()
        self.seal()
        payload=dict(kind='SCOPE_RESOLUTION',slice_id='S1',objective=self.f.row['objective'],
                     source_sha256=self.f.digest,base='c'*40,packet_sha256='d'*64,
                     expected_files=['docs/resolved.md'],author=dict(agent='supervisor',instance='scope author'))
        self.reviewed(payload,'plan-scopes','S1','c'*40)
        with self.assertRaisesRegex(ValueError, 'measured base differs'): self.generate(sid='S1')
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())
        self.assertFalse((self.f.root/'agreement-inputs/S1.json').exists())

    def test_mini_bundle_cannot_claim_derived_scope_resolution_authority(self):
        self.child['scope_resolution']=dict(base=self.f.base,packet_sha256='d'*64,evidence_sha256='e'*64)
        self.seal()
        with self.assertRaisesRegex(ValueError,'unapproved/edited/duplicate mini-replan child'):
            self.generate()
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())

    def test_candidate_only_child_and_missing_completion_fail_closed(self):
        (self.f.root/'plan-completions.tsv').unlink()
        (self.state/'plan-packets').mkdir()
        (self.state/'plan-packets/CHILD.md').write_text(json.dumps(self.child))
        with self.assertRaisesRegex(ValueError, 'unknown/ambiguous'): self.generate(owner=self.owner)

    def subdivide(self, parent, child, number=9):
        receipt=dict(kind='PURE_SPLIT',author={'role':'supervisor'},parent=parent['slice_id'],
                     objective=parent['objective'],children=[child],
                     assents=[dict(agent=agent,assent='AGREE') for agent in ('Claude','Codex')])
        ref=self.save(number,receipt)
        proposal=dict(parent=parent['slice_id'],objective=parent['objective'],children=[child],
                      supervisor_receipt=dict(url=ref['evidence_url'],sha256=ref['evidence_sha256']))
        directory=self.state/'plan-splits';directory.mkdir(exist_ok=True)
        path=directory/(child['slice_id']+'.json');path.write_text(json.dumps(proposal))
        return path,proposal,ref

    def test_mini_replan_then_pure_split_retains_verified_ancestor_projection(self):
        parent=copy.deepcopy(self.child)
        leaf=dict(copy.deepcopy(parent),slice_id='LEAF',order=1.0011)
        path,proposal,ref=self.subdivide(parent,leaf)
        self.assertEqual(self.generate(sid='LEAF')['open_questions'],[])
        target=self.f.root/'agreement-inputs/LEAF.json';value=json.loads(target.read_text())
        self.assertIn(ref['evidence_url'],{r['source'] for r in value['primary_evidence']})
        self.assertIn(self.save(3,self.payload)['evidence_url'],{r['source'] for r in value['primary_evidence']})
        self.child=leaf
        self.consume(value)
        self.generate(sid='LEAF',refresh=True)
        target.unlink()
        proposal['supervisor_receipt']['sha256']='0'*64;path.write_text(json.dumps(proposal))
        with self.assertRaisesRegex(ValueError,'unapproved or scope-changing'):self.generate(sid='LEAF')

    def test_nested_splits_resolve_parents_independently_of_filename_order(self):
        self.f.row['kind']='PR';self.f.save_plan();self.ledger([])
        (self.f.root/'plan-completions.tsv').write_text('')
        parent=dict(copy.deepcopy(self.f.row),slice_id='Z-PARENT',order=1.001)
        leaf=dict(copy.deepcopy(parent),slice_id='A-LEAF',order=1.0011)
        self.subdivide(self.f.row,parent,number=90)
        self.subdivide(parent,leaf,number=91)
        self.assertEqual(self.generate(sid='A-LEAF')['open_questions'],[])
        self.assertEqual(self.generate(sid='S1')['open_questions'],[])
        self.assertEqual(self.generate(sid='A-LEAF',refresh=True)['open_questions'],[])

    def test_orphan_split_still_refuses_after_overlay_fixed_point(self):
        absent=dict(copy.deepcopy(self.child),slice_id='ABSENT')
        leaf=dict(copy.deepcopy(absent),slice_id='ORPHAN',order=1.002)
        self.subdivide(absent,leaf)
        with self.assertRaisesRegex(ValueError,'split proposal has no parent/children'):
            self.generate(sid='S1')

    def test_inherited_task_metadata_uses_selected_root_during_bootstrap_and_refresh(self):
        body=b'Pinned inherited context\n';name='selected-context.md'
        (self.f.root/name).write_bytes(body)
        reference=dict(source='tasks:'+name,sha256=sha(body))
        self.assertNotIn(name,self.f.row['objective'])
        self.f.row.update(kind='PR',source_refs=[reference]);self.f.save_plan();self.ledger([])
        (self.f.root/'plan-completions.tsv').write_text('')
        self.child=dict(copy.deepcopy(self.f.row),slice_id='CHILD',order=1.001)
        self.subdivide(self.f.row,self.child)
        with patch.object(sources,'TASKS',self.f.root/'unrelated-default'):
            self.assertEqual(self.generate()['open_questions'],[])
            self.assertEqual(self.generate(refresh=True)['open_questions'],[])
        self.assertIn(reference,self.saved()['primary_evidence'])

    def test_pure_split_retains_parent_objective_and_existing_primary_contract(self):
        self.f.row['kind'] = 'PR'; self.f.save_plan(); self.ledger([])
        (self.f.root/'plan-completions.tsv').write_text('')
        self.child = dict(copy.deepcopy(self.f.row), slice_id='CHILD', order=1.001)
        receipt = dict(kind='PURE_SPLIT', author={'role': 'supervisor'}, parent='S1',
                       objective=self.f.row['objective'], children=[self.child],
                       assents=[dict(agent=agent, assent='AGREE') for agent in ('Claude', 'Codex')])
        ref = self.save(9, receipt)
        proposal = dict(parent='S1', objective=self.f.row['objective'], children=[self.child],
                        supervisor_receipt=dict(url=ref['evidence_url'], sha256=ref['evidence_sha256']))
        directory = self.state/'plan-splits'; directory.mkdir()
        (directory/'CHILD.json').write_text(json.dumps(proposal))
        self.assertEqual(self.generate()['open_questions'], [])
        self.assertIn(dict(source='tasks:'+sources.V53_FILE, sha256=self.f.digest), self.saved()['primary_evidence'])
        self.consume(self.saved())
        target = self.f.root/'agreement-inputs/CHILD.json'; target.unlink()
        proposal['children'][0]['expected_files'] = ['docs/unauthorized.md']
        (directory/'CHILD.json').write_text(json.dumps(proposal))
        with self.assertRaisesRegex(ValueError, 'unapproved or scope-changing'): self.generate()


if __name__ == '__main__':
    unittest.main()
