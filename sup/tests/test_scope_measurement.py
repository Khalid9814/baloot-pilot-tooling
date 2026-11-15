"""Hosted-only scope production tests: fake Git/provider/model effects.

Objectives/open strings/exact initial paths below are current master-plan
excerpts read on khalidWorks 2026-11-14, not proof of the complete pinned v53
file. Repository paths/content and model replies are deliberately fake fixtures.
"""
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from scope_production import contract as c
from scope_production.producer import produce as real_produce, retain, install
from sup.tests.scope_transaction_fixture import FixtureEffects
from sup.tests import scope_authority_fixture as canonical_fixture
from scope_production.remedy import before_packet
from plan_scope_resolution import apply_scopes
from plan_scope import effective_expected_files

def produce(plan,row,provider,base,callback,**options):
    return real_produce(plan,row,provider,base,FixtureEffects(provider,callback),**options)


BASE = 'a'*40
SHAPES = [
    dict(slice_id='LR125-C2', expected_files=['docs/architecture/VERIFIER_CONSOLIDATION.md'],
         objective='Each obligation of the candidate verifier (verify-mobile-auth-otp-api-client-endpoint-source-runtime-contract-gate.mjs) is owned by a named surviving check, proven by a detector-bound before/after mutation.',
         expected_files_open=['surviving verifier tests that gain the mutations']),
    dict(slice_id='V14-LAYTIMING', expected_files=[],
         objective='the project lay/reveal timing verifier admits the sealed v1.4 OWN-8 reveal timing (6/5/4 s) and rejects v1.3/unknown versions, as packeted in c6558982821 (refresh on current main)',
         expected_files_open=['scripts/verify-*lay-timing*.mjs', 'scripts/verify-*lay-timing*.test.mjs']),
    dict(slice_id='V14-MOBILE0039', expected_files=[],
         objective='re-derive the lost a715356d MOBILE-0039 repair from source (root cause, not a patch) so the C-PUR0 verification lane is green',
         expected_files_open=['(two files per #1527 c6615889262; re-derive)'])]
TARGETS = {'LR125-C2':[['scripts/surviving-verifier.test.mjs']],
           'V14-LAYTIMING':[['scripts/verify-project-lay-timing.mjs'], ['scripts/verify-project-lay-timing.test.mjs']],
           'V14-MOBILE0039':[['apps/mobile/client.ts', 'apps/mobile/client.test.ts']]}


class ScopeMeasurement(unittest.TestCase):
    def setUp(self):
        self.calls=[]
        self.select(SHAPES[0])

    def select(self,shape):
        fixture=canonical_fixture.AuthorityFixture();fixture.setUp();self.addCleanup(fixture.doCleanups)
        self.fixture=fixture;self.f=fixture.f;self.e=fixture.e
        self.f.row.update(copy.deepcopy(shape),kind='PR',status='TODO',packet_state='TO_WRITE',depends_on=[])
        self.f.files.update({'docs/source.md':'Fixture requirement: exact implementation and detector-bound tests.\n',
                            'docs/architecture/VERIFIER_CONSOLIDATION.md':'Existing survivor map.\n'})
        self.f.save_plan();self.e.ledger([])
        (self.f.root/'plan-completions.tsv').unlink()
        self.plan=fixture.plan();self.row=next(r for r in self.plan['slices'] if r['slice_id']==shape['slice_id'])
        self.root=fixture.state;self.p=fixture.provider(self.plan)
        self.p.files={path:raw.encode() for path,raw in self.f.files.items()}
        self.p.remote=self.e.artifacts
        self.p.remote.update({
            'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6558982821':b'Fixture approved timing source: implementation and detector tests.',
            'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6615889262':b'Fixture two-file prerequisite source: client implementation and its tests.'})
        return self.plan,self.row

    def model(self, agent, stage, request):
        self.calls.append((agent, stage, copy.deepcopy(request)))
        identity = dict(agent=agent, model='fake-'+agent, instance=stage+'-'+str(len(self.calls)))
        if stage == 'discover': answer = dict(inspect=['docs/source.md'])
        elif stage == 'measure':
            paths = TARGETS[request['slice_id']]
            coverage = [dict(index=i, entry=entry, paths=paths[i], reason='Fixture source requires implementation and detector tests',
                             citations=[dict(path='docs/source.md', sha256=c.sha(self.p.files['docs/source.md']), quote='detector-bound tests')])
                        for i, entry in enumerate(request['open_entries'])]
            exact = sorted(set(request['original_expected_files']) | {p for row in paths for p in row})
            answer = dict(expected_files=exact, new_paths=sorted(p for p in exact if p not in self.p.files), coverage=coverage)
        else: answer = dict(outcome='PASS', findings=[], reason='Compared every exact open entry, objective and cited source to complete path/test coverage')
        return dict(identity=identity, answer=answer)

    def record(self): return self.p.scope_proposals()[0]

    def test_three_actual_source_shapes_measure_then_enter_debate_scope(self):
        for shape in SHAPES:
            with self.subTest(slice_id=shape['slice_id']):
                plan,row=self.select(shape);before=copy.deepcopy(plan)
                self.assertIn('SCOPE_MEASUREMENT_REQUIRED', effective_expected_files(row, None)['error'])
                from scope_production.requests import pending
                request=pending(row,self.p,self.root)
                self.assertEqual(request['request'],'SCOPE_MEASUREMENT')
                self.assertEqual(request['base'],BASE)
                self.assertFalse(Path(request['packet']).exists())
                outcome = produce(plan, row, self.p, BASE, self.model)
                self.assertEqual(outcome['status'], 'installed')
                # Limit this provider view to this plan's one slice.
                with patch.object(self.p, 'scope_proposals', return_value=[r for r in self.p.scope_proposals() if r['_scope_id']==row['slice_id']]):
                    measured = apply_scopes(plan, self.p)['slices'][0]
                scope = effective_expected_files(measured, None, base=BASE)
                self.assertIsNone(scope['error'])
                self.assertTrue(set(shape['expected_files']) <= set(scope['expected_files']))
                self.assertEqual(set(scope['expected_files']), set(shape['expected_files']) | {p for group in TARGETS[row['slice_id']] for p in group})
                self.assertEqual(plan, before)
                self.assertNotIn('packet_sha256', measured['scope_measurement'])
                self.assertIn('SCOPE_MEASUREMENT_REQUIRED', effective_expected_files(measured, None, base='c'*40)['error'])
                from sup.tests.scope_debate_fixture import agreed
                actual,_,_,agreement,_=agreed(self,self.fixture,row['slice_id'])
                self.assertEqual(actual['expected_files'],scope['expected_files'])
                self.assertTrue(agreement['agreement_url'].startswith('https://github.com/'))
        self.assertEqual([stage for _,stage,_ in self.calls].count('review-codex'), 3)
        self.assertEqual([stage for _,stage,_ in self.calls].count('review-claude'), 3)

    def test_missing_one_open_entry_prevents_reviews_install_and_owner_fallback(self):
        plan,row=self.select(SHAPES[1])
        def incomplete(agent, stage, request):
            result = self.model(agent, stage, request)
            if stage == 'measure': result['answer']['coverage'].pop()
            return result
        with patch('owner_telegram.Bridge.ask') as ask,patch('owner_telegram.Bridge.call') as send:
            with self.assertRaisesRegex(ValueError,'every open entry'):produce(plan,row,self.p,BASE,incomplete)
            ask.assert_not_called();send.assert_not_called()
        self.assertFalse((self.root/'plan-scopes'/('V14-LAYTIMING.json')).exists())
        self.assertEqual([stage for _,stage,_ in self.calls], ['discover', 'measure'])

    def test_guarded_scope_reads_current_owner_without_question_or_transport(self):
        plan,row=self.select(SHAPES[1])
        # Reading current chained authority is required; sending a technical
        # path question is not. Guard the actual question/transport seams.
        owner=self.p.owner
        with patch.object(owner,'blocks',wraps=owner.blocks) as blocks, \
                patch('owner_telegram.Bridge.ask') as ask,patch('owner_telegram.Bridge.call') as send:
            self.assertIn('SCOPE_MEASUREMENT_REQUIRED',effective_expected_files(row,owner)['error'])
            self.assertGreater(blocks.call_count,0)
            ask.assert_not_called();send.assert_not_called()

    def test_unchanged_success_resume_has_no_new_model_calls(self):
        produce(self.plan, self.row, self.p, BASE, self.model)
        self.assertEqual(len(self.calls), 4)
        outcome = produce(self.plan, self.row, self.p, BASE, Mock(side_effect=AssertionError('duplicate model call')))
        self.assertEqual(outcome['status'], 'installed')

    def test_one_review_failure_retains_proposal_and_resumes_after_bounded_backoff(self):
        def unavailable(agent, stage, request):
            if stage == 'review-claude': raise OSError('fixture transport failed')
            return self.model(agent, stage, request)
        with self.assertRaisesRegex(ValueError,'outcome unknown'): produce(self.plan, self.row, self.p, BASE, unavailable)
        self.assertFalse((self.root/'plan-scopes'/'LR125-C2.json').exists())
        with self.assertRaisesRegex(ValueError, 'backoff'):
            produce(self.plan, self.row, self.p, BASE, Mock(side_effect=AssertionError('must reuse confirmed phases')))
        before = len(self.calls)
        with self.assertRaisesRegex(ValueError,'backoff'):
            produce(self.plan,self.row,self.p,BASE,self.model,retry=True)
        with patch('scope_production.phases.time.time',return_value=10000000000):
            produce(self.plan, self.row, self.p, BASE, self.model, retry=True)
        self.assertEqual(len(self.calls), before+1)
        self.assertEqual(self.calls[-1][1], 'review-claude')

    def test_bad_citation_or_glob_resolution_never_installs(self):
        for bad in ('quote', 'hash', 'path'):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                self.p.state = Path(tmp)
                def invalid(agent, stage, request):
                    result = self.model(agent, stage, request)
                    if stage == 'measure':
                        citation = result['answer']['coverage'][0]['citations'][0]
                        citation[{'hash':'sha256', 'quote':'quote', 'path':'path'}[bad]] = 'wrong'
                    return result
                with self.assertRaises(ValueError): produce(self.plan, self.row, self.p, BASE, invalid)
                self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_reviewer_identity_and_final_digest_cannot_be_reused_or_forged(self):
        produce(self.plan, self.row, self.p, BASE, self.model)
        record = self.record()
        payload = c.record_artifact(self.p, record['proposal'])
        for field, value in [('sha256', 'c'*64), ('outcome', 'FAIL'), ('findings', ['missing test']),
                             ('open_entries_sha256', 'd'*64), ('reason', '')]:
            changed = copy.deepcopy(record)
            review = c.record_artifact(self.p, changed['reviews'][0]); review[field] = value
            changed['reviews'][0] = retain(self.p.state, review)
            with self.subTest(field=field), self.assertRaises(ValueError): c.validate_record(self.plan, self.row, changed, self.p)
        changed = copy.deepcopy(record)
        review = c.record_artifact(self.p, changed['reviews'][0])
        review['reviewer']['instance'] = payload['measurement_agent']['instance']
        changed['reviews'][0] = retain(self.p.state, review)
        with self.assertRaisesRegex(ValueError, 'independent'): c.validate_record(self.plan, self.row, changed, self.p)

    def test_artifact_tamper_and_escaping_reference_are_refused(self):
        produce(self.plan, self.row, self.p, BASE, self.model)
        record = self.record(); digest = record['proposal']['evidence_sha256']
        path = self.root/'plan-scope-artifacts'/(digest+'.json')
        path.write_bytes(path.read_bytes()+b' ')
        measured = apply_scopes(self.plan, self.p)['slices'][0]
        self.assertIn('scope_resolution_problem', measured)
        self.assertEqual(measured['expected_files'], self.row['expected_files'])
        with self.assertRaisesRegex(ValueError, 'hash differ'): c.read_artifact(self.p, c.PREFIX+digest)
        with self.assertRaisesRegex(ValueError, 'invalid scope artifact'): c.read_artifact(self.p, c.PREFIX+'../escape')

    def test_symlinked_artifact_directory_is_refused_before_model_execution(self):
        elsewhere = self.root/'elsewhere'; elsewhere.mkdir()
        (self.root/'plan-scope-measurements').symlink_to(elsewhere, target_is_directory=True)
        callback = Mock(side_effect=AssertionError('models must not run'))
        with self.assertRaisesRegex(ValueError, 'symlinked'):
            produce(self.plan, self.row, self.p, BASE, callback)
        callback.assert_not_called()

    def test_missing_explicit_packet_reference_blocks_before_model_or_owner_question(self):
        plan,row=self.select(SHAPES[2])
        self.p.remote.clear()
        callback = Mock(side_effect=AssertionError('missing authority source must block before model'))
        with self.assertRaises(KeyError): produce(plan, row, self.p, BASE, callback)
        callback.assert_not_called()
        self.assertFalse((self.root/'plan-scopes').exists())

    def test_referenced_packet_body_stays_out_of_installed_scope_proposal(self):
        plan,row=self.select(SHAPES[2])
        produce(plan, row, self.p, BASE, self.model)
        record = self.p.scope_proposals()[0]
        payload = c.record_artifact(self.p, record['proposal'])
        self.assertEqual(len(payload['primary_sources']), 1)
        source = payload['primary_sources'][0]['source']
        self.assertEqual(payload['primary_sources'][0]['sha256'], c.sha(self.p.remote[source]))
        self.assertNotIn(self.p.remote[source].decode(), json.dumps(payload))
        self.assertIn(source, self.calls[0][2]['primary_sources'])
        self.assertIn('github:issues/comments/'+source.rsplit('-',1)[1], self.p.inputs)
        self.p.remote[source] += b' changed'
        with self.assertRaisesRegex(ValueError, 'cited source-plan reference'):
            c.validate_record(plan, row, record, self.p)

    def test_declared_task_source_honors_existing_pin_and_is_replay_inventoried(self):
        raw=b'Fixture scope rationale requiring mutation tests.'
        plan,row=self.select(dict(SHAPES[0],notes='tasks:scope-note.md@'+c.sha(raw)))
        tasks=self.f.root;(tasks/'scope-note.md').write_bytes(raw)
        with patch.object(self.p,'task_document',wraps=self.p.task_document) as task:
            produce(plan,row,self.p,BASE,self.model)
            task.assert_called_with('tasks:scope-note.md',c.sha(raw))
        self.assertEqual(self.p.inputs[str(tasks/'scope-note.md')],raw)
        payload=c.record_artifact(self.p,self.record()['proposal'])
        self.assertIn(dict(source='tasks:scope-note.md',sha256=c.sha(raw)),payload['primary_sources'])
        callback=Mock(side_effect=AssertionError('drifted source must block'))
        # The pinned declaration remains unchanged while its source drifts.
        (tasks/'scope-note.md').write_bytes(raw+b' changed')
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):
            produce(plan,row,self.p,BASE,callback)
        callback.assert_not_called()
        # Also retain the original wrong-declaration-pin negative case, now
        # within a genuinely adopted fixture plan rather than caller JSON.
        plan,row=self.select(dict(SHAPES[0],notes='tasks:scope-note.md@'+'f'*64))
        (self.f.root/'scope-note.md').write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'sha256 mismatch'):
            produce(plan,row,self.p,BASE,callback)
        callback.assert_not_called()

    def test_source_glob_must_match_each_concrete_resolution(self):
        plan,row=self.select(SHAPES[1])
        def mismatch(agent, stage, request):
            result = self.model(agent, stage, request)
            if stage == 'measure': result['answer']['coverage'][0]['paths'] = ['docs/unrelated.md']
            return result
        with self.assertRaisesRegex(ValueError, 'source-plan glob'): produce(plan, row, self.p, BASE, mismatch)
        self.assertFalse((self.root/'plan-scopes').exists())

    def test_partial_nonempty_scope_runs_executable_remedy_before_packet(self):
        import os
        from plan_remedy import reservation,load_allowed
        a=SimpleNamespace(base=BASE,root=self.root,repo=self.f.root,state=self.root,
            plan=self.f.root/'master-plan-v53.json',completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv')
        child=Mock(side_effect=lambda *args:(produce(self.plan,self.row,self.p,BASE,self.model),0)[1])
        log=Mock()
        (self.root/'load-level').write_text('LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED=1000\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'),patch('time.time',return_value=1000), \
                patch('scope_production.remedy.subprocess.check_output',return_value=BASE+'\n'), \
                reservation(a.state,self.row['slice_id']) as fd:
            self.assertIsNotNone(fd)
            self.assertEqual(before_packet(self.row,a,fd,child,log,load_allowed,plan=self.plan),0)
        command=child.call_args.args[0]
        self.assertIn('--measure-slice',command)
        self.assertIn('LR125-C2',command)
        self.assertEqual(child.call_args.args[2],fd)
        self.assertNotIn('owner-ask',' '.join(command))
        self.assertTrue((self.root/'plan-scopes/LR125-C2.json').is_file())

    def test_exact_blob_hash_prevents_text_normalization_claim(self):
        tree = c.inventory(self.p, BASE)
        tree['docs/source.md']['blob'] = 'c'*40
        with self.assertRaisesRegex(ValueError, 'exact Git blob'): c.source(self.p, BASE, 'docs/source.md', tree)
        tree['docs/source.md']['mode'] = '120000'
        with self.assertRaisesRegex(ValueError, 'regular blob'): c.source(self.p, BASE, 'docs/source.md', tree)


if __name__ == '__main__': unittest.main()
