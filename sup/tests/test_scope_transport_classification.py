"""Hosted transport classification requires typed, current full-proof negative evidence."""
import contextlib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from sup.tests import test_scope_child_transport as fixture
from scope_production import cli,contract,refusal
from scope_production.phases import SemanticRefusal


class ScopeTransportClassification(unittest.TestCase):
    def fixture(self):
        f=fixture.ScopeChildTransport();f.setUp();self.addCleanup(f.doCleanups);return f

    def test_bare_rc2_is_failed_and_limited_then_reconciliation_only(self):
        f=self.fixture();child=Mock(return_value=2)
        for attempt in range(1,4):
            self.assertEqual(f.hook(child),2)
            self.assertTrue(all(r['status']=='failed' and r['attempt']==attempt for r in f.records()))
            f.now+=60*attempt+1
        self.assertEqual(f.hook(child),0);self.assertEqual(child.call_count,4)
        self.assertIn('--reconcile-only',child.call_args.args[0]);self.assertLessEqual(child.call_args.args[-1],60)
        self.assertTrue(all(r['attempt']==3 for r in f.records()));self.assertEqual(f.calls,[])

    def test_forged_or_misbound_child_refusal_cannot_establish_permanent_dispute(self):
        f=self.fixture()
        def child(argv,*unused):
            args=SimpleNamespace(state=f.state,measure_slice='CHILD',attempt_binding='f'*64,
                attempt_nonce=argv[argv.index('--attempt-nonce')+1])
            refusal.publish(args,SemanticRefusal('forged',dict(evidence_url='scope-artifact:'+'0'*64,evidence_sha256='0'*64)))
            return 2
        self.assertEqual(f.hook(child),2)
        self.assertTrue(all(r['status']=='failed' for r in f.records()));self.assertEqual(f.calls,[])

    def test_real_negative_proof_with_missing_confirmed_ledger_is_not_sticky(self):
        f=self.fixture()
        def child(argv,*unused):
            rc=f.semantic_child(argv)
            for path in (f.state/'plan-scope-measurements').rglob('review-codex-attempts.json'):
                ledger=json.loads(path.read_bytes());ledger['attempts'][-1]['status']='unknown';path.write_text(json.dumps(ledger))
            return rc
        self.assertEqual(f.hook(child),2)
        self.assertTrue(all(r['status']=='failed' for r in f.records()))
        self.assertEqual(f.calls,['discover','measure','review-codex'])

    def test_pass_review_cannot_be_published_as_a_proven_semantic_refusal(self):
        f=self.fixture();plan=f.measure();p=f.provider(plan)
        record=json.loads((f.state/'plan-scopes/CHILD.json').read_bytes())
        (f.state/'plan-scopes').rename(f.state/'parked-scopes')
        def child(argv,*unused):
            args=SimpleNamespace(state=f.state,measure_slice='CHILD',attempt_binding=argv[argv.index('--attempt-binding')+1],
                attempt_nonce=argv[argv.index('--attempt-nonce')+1])
            refusal.publish(args,SemanticRefusal('false classification',record['reviews'][0]));return 2
        self.assertEqual(f.hook(child),2);self.assertTrue(all(r['status']=='failed' for r in f.records()))
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude'])

    def catalog_recovery(self,reapprove=False):
        f=self.fixture();plan=f.measure();p=f.provider(plan)
        record=json.loads((f.state/'plan-scopes/CHILD.json').read_bytes())
        payload=contract.record_artifact(p,record['proposal']);reviews=[contract.record_artifact(p,r) for r in record['reviews']]
        catalog=dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=[payload['discovery_proof'],payload['measurement_proof'],*[r['proof'] for r in reviews]])
        (f.state/'plan-scopes').rename(f.state/'seed-scopes');(f.state/'plan-scope-measurements').rename(f.state/'seed-transactions')
        f.a.scope_proof_catalog=f.state/'catalog.json';f.a.scope_proof_catalog.write_text(json.dumps(dict(catalog,proofs=[])))
        calls=[]
        def child(argv,env,fd,root,sid,timeout):
            calls.append(argv)
            def option(name):return argv[argv.index('--'+name)+1] if '--'+name in argv else None
            args=SimpleNamespace(**vars(f.a),measure_slice=sid,proof_catalog=f.a.scope_proof_catalog,
                comment_command_json=None,reservation_fd=fd,reconcile_only='--reconcile-only' in argv,
                attempt_binding=option('attempt-binding'),attempt_nonce=option('attempt-nonce'))
            with contextlib.redirect_stdout(io.StringIO()),patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('live model fallback')):
                return cli.measured(args,f.selected,fd,f.state)
        self.assertEqual(f.hook(child),1);self.assertEqual(len(calls),1)
        action=json.loads((f.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'local-refusal');self.assertIn('four independently proven',action['reason'])
        self.assertTrue(all(r['status']=='failed' and r['attempt']==1 for r in f.records()))
        self.assertFalse((f.state/'plan-scope-measurements').exists())
        if reapprove:
            from scope_production import remedy
            before=remedy.source_identity(f.selected,f.row,f.a,f.f.base)
            question='Approve mini-replan S1 sha256='+f.e.payload['digest']+'?'
            no='- 2026-11-12T00:00:06Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «no»'
            yes='- 2026-11-12T00:00:07Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «yes»'
            f.e.ledger([*f.e.extra,no,yes]);f.e.payload['owner']=dict(evidence_url='ledger:2026-11-12T00:00:07Z',evidence_sha256=contract.sha(yes.encode()))
            f.e.publish_completion()
            self.assertEqual(remedy.source_identity(f.selected,f.row,f.a,f.f.base),before)
        f.a.scope_proof_catalog.write_text(json.dumps(catalog));f.now+=1
        self.assertEqual(f.hook(child),0)
        self.assertTrue(all('--reconcile-only' in argv for argv in calls[1:]))  # no new attempt during backoff
        self.assertTrue(all(r['attempt']==1 for r in f.records()))
        f.now+=60;self.assertEqual(f.hook(child),0)
        self.assertEqual(sum('--reconcile-only' not in argv for argv in calls),2)
        self.assertTrue(all(r['status']=='succeeded' and r['attempt']==2 for r in f.records()))
        self.assertTrue((f.state/'plan-scopes/CHILD.json').is_file())
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude'])  # fixture seed only

    def test_bad_catalog_then_same_path_correction_uses_bounded_second_attempt(self):self.catalog_recovery()

    def test_valid_mini_reapproval_same_source_does_not_keep_false_dispute(self):self.catalog_recovery(reapprove=True)

    def test_genuine_semantic_refusal_survives_valid_mini_reapproval_same_source(self):
        from scope_production import remedy
        f=self.fixture();child=Mock(side_effect=f.semantic_child)
        before=remedy.source_identity(f.selected,f.row,f.a,f.f.base)
        self.assertEqual(f.hook(child),2)
        question='Approve mini-replan S1 sha256='+f.e.payload['digest']+'?'
        no='- 2026-11-12T00:00:06Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «no»'
        yes='- 2026-11-12T00:00:07Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «yes»'
        f.e.ledger([*f.e.extra,no,yes]);f.e.payload['owner']=dict(evidence_url='ledger:2026-11-12T00:00:07Z',evidence_sha256=contract.sha(yes.encode()))
        f.e.publish_completion();f.now+=10000
        self.assertEqual(remedy.source_identity(f.selected,f.row,f.a,f.f.base),before)
        self.assertEqual(f.hook(child),0);self.assertEqual(child.call_count,1)
        self.assertTrue(any(r['status']=='semantic-refusal' for r in f.records()))
        self.assertEqual(f.calls,['discover','measure','review-codex'])

    def test_reconciliation_recovers_confirmed_negative_without_new_models_or_attempt(self):
        f=self.fixture();calls=[]
        def child(argv,*unused):
            calls.append(argv)
            if len(calls)==1:f.semantic_child(argv);return 1  # confirmed FAIL, lost transport outcome
            if '--reconcile-only' in argv:return f.semantic_child(argv)
            return 1
        for attempt in range(1,4):
            self.assertEqual(f.hook(child),1);f.now+=60*attempt+1
        self.assertEqual(f.hook(child),0)
        self.assertEqual(len(calls),4);self.assertIn('--reconcile-only',calls[-1])
        self.assertTrue(all(r['status']=='semantic-refusal' and r['attempt']==3 for r in f.records()))
        self.assertTrue(all('semantic_transport' in r for r in f.records()))
        f.a.codex_model='different';f.now+=10000
        with patch('scope_production.generation.current',return_value='f'*64):self.assertEqual(f.hook(child),0)
        self.assertEqual(len(calls),4);self.assertEqual(f.calls,['discover','measure','review-codex'])
