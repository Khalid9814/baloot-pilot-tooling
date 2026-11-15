"""Hosted parent verifies pending proof without consuming retries or packet authority."""
import json
from types import SimpleNamespace
from unittest.mock import Mock,patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests import test_scope_cli_partition_wait as cli_fixture
from sup.tests import test_scope_child_transport as transport_fixture
from scope_production import contract,waiting
from agreement_producer_parts.task_context import measurement_source


class ScopePartitionTransport(AuthorityFixture):
    arguments=cli_fixture.ScopeCliPartitionWait.arguments
    synthetic=cli_fixture.ScopeCliPartitionWait.synthetic
    invoke=cli_fixture.ScopeCliPartitionWait.invoke
    subdivision=cli_fixture.ScopeCliPartitionWait.subdivision
    split_parent=cli_fixture.ScopeCliPartitionWait.split_parent
    prepare=cli_fixture.ScopeCliPartitionWait.prepare
    observation=transport_fixture.ScopeChildTransport.observation
    hook=transport_fixture.ScopeChildTransport.hook
    records=transport_fixture.ScopeChildTransport.records

    def transport(self):
        self.cli_args=self.prepare();self.now=1000
        self.a=SimpleNamespace(**vars(self.cli_args));self.a.root=self.state
        self.a.scope_config=None;self.a.scope_proof_catalog=None
        self.a.codex_model='fake-Codex';self.a.claude_model='fake-Claude'
        self.selected=self.plan();self.row=next(s for s in self.selected['slices'] if s['slice_id']=='CHILD')
        def child(argv,*unused):
            self.cli_args.attempt_binding=argv[argv.index('--attempt-binding')+1]
            self.cli_args.attempt_nonce=argv[argv.index('--attempt-nonce')+1]
            self.cli_args.reconcile_only='--reconcile-only' in argv
            return self.invoke(self.cli_args)
        return Mock(side_effect=child)

    def test_verified_pending_wait_polls_without_child_model_or_attempt_spending(self):
        child=self.transport();self.assertEqual(self.hook(child),76)
        self.assertTrue(all(r['status']=='partition-waiting' and r['attempt']==1 for r in self.records()))
        self.now+=10;self.assertEqual(self.hook(child),0)
        self.now+=61;self.assertEqual(self.hook(child),0)
        self.assertEqual(child.call_count,1);self.assertEqual(len(self.calls),8)
        self.assertEqual(self.path.read_bytes(),self.old)
        self.assertTrue(all(r['status']=='partition-waiting' and r['attempt']==1 and r['next_due']<=self.now+180 for r in self.records()))

    def test_rc76_without_bound_pending_receipt_is_failed_transport(self):
        self.transport();child=Mock(return_value=76)
        self.assertEqual(self.hook(child),76)
        self.assertTrue(all(r['status']=='failed' for r in self.records()))
        self.assertEqual(len(self.calls),4);self.assertEqual(self.path.read_bytes(),self.old)

    def test_corrupt_retained_pending_proof_cannot_sustain_supervisor_wait(self):
        child=self.transport();self.assertEqual(self.hook(child),76)
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes());p=self.provider(self.plan())
        pending=contract.record_artifact(p,action['pending']);record=contract.record_artifact(p,pending['record'])
        proof=self.state/'plan-scope-artifacts'/(record['proposal']['evidence_sha256']+'.json')
        proof.write_bytes(proof.read_bytes()+b'tamper');self.now+=61
        with self.assertRaisesRegex(ValueError,'hash differ'):self.hook(child)
        self.assertEqual(child.call_count,1);self.assertEqual(self.path.read_bytes(),self.old)

    def test_owner_revoked_after_child_pending_refuses_parent_wait_authority(self):
        child=self.transport();actual=child.side_effect
        def revoke(*args):
            result=actual(*args);self.e.seal(later='no');return result
        child.side_effect=revoke
        self.assertEqual(self.hook(child),76)
        self.assertTrue(all(r['status']=='failed' for r in self.records()))
        self.assertEqual(self.path.read_bytes(),self.old);self.assertEqual(len(self.calls),8)

    def test_wrong_nonce_in_pending_receipt_is_not_replayable(self):
        child=self.transport();actual=child.side_effect
        def forge(*args):
            result=actual(*args);path=waiting.path(self.state,self.cli_args.attempt_nonce)
            value=json.loads(path.read_bytes());value['nonce']='f'*32;path.write_text(json.dumps(value));return result
        child.side_effect=forge
        self.assertEqual(self.hook(child),76)
        self.assertTrue(all(r['status']=='failed' for r in self.records()))
        self.assertEqual(self.path.read_bytes(),self.old)

    def test_only_actual_supervisor_activation_opens_canonical_packet_path(self):
        child=self.transport();self.assertEqual(self.hook(child),76)
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes());plan=self.plan();p=self.provider(plan)
        source,_,_,_=measurement_source(p,'CHILD',self.f.base)
        pending=contract.record_artifact(p,action['pending']);record=contract.record_artifact(p,pending['record'])
        payload,metadata=contract.validate_record(plan,source,record,p)
        parent=dict(source,expected_files=payload['expected_files'],scope_measurement=metadata)
        prior=contract.record_artifact(p,pending['partitions'][0])
        children=[dict(parent,slice_id=c['slice_id'],order=c['order'],title=c['title']) for c in prior['children']]
        receipt=dict(kind='PURE_SPLIT',author=dict(role='supervisor'),parent='CHILD',objective=source['objective'],children=children,
            replaces_partition_sha256=contract.sha(contract.encoded(prior)),assents=[dict(agent=x,assent='AGREE') for x in ('Claude','Codex')])
        self.cli_args.reconcile_partitions=self.state/'reconcile-input.json'
        self.cli_args.reconcile_partitions.write_text(json.dumps(dict(pending=action['pending'],supervisor_receipts=[self.e.save(96,receipt)])))
        self.observation()
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:self.now):
            from sup.tests.scope_cli_fixture import run
            rc,output=run(self,'--reconcile-partitions',self.cli_args.reconcile_partitions)
            self.assertEqual(rc,0)
            self.assertEqual(json.loads(output)['status'],'installed')
        result=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(result['status'],'installed');self.assertNotEqual(self.path.read_bytes(),self.old)
        self.selected=self.plan();self.row=next(s for s in self.selected['slices'] if s['slice_id']=='CHILD')
        self.assertIsNone(self.hook(child));self.assertEqual(child.call_count,1);self.assertEqual(len(self.calls),8)

        from sup.tests.scope_debate_fixture import agreed
        from agreement_producer_parts.task_context import verified_row
        import plan_agreement
        import shutil
        # The old receipt still exists, but cannot authorize its stale child.
        old_child=prior['children'][0]
        current=self.plan();provider=self.provider(current)
        self.assertFalse(provider.pure_split(old_child))
        sid=children[0]['slice_id']
        row,provider,packet,agreement,_=agreed(self,self,sid)
        self.assertTrue(self.engine(current,provider).generated(row))
        replay,_=self.replay(provider);shutil.rmtree(self.f.root)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live read forbidden')):
            actual=verified_row(replay,sid,self.f.base)
            self.assertEqual(actual,row)
            self.assertEqual(plan_agreement.check(replay,actual,packet,self.f.base)['packet_sha256'],agreement['packet_sha256'])
