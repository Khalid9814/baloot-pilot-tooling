"""Hosted real scheduler/tick fairness, source checks, budgets and SID reservations."""
import contextlib
import json
import os
from types import SimpleNamespace
from unittest.mock import patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests import test_scope_child_transport as transport_fixture
from sup.tests import test_scope_request_renewal as renewal_fixture
from agreement_producer_parts.scheduling import scheduled
from scope_production import requests,waiting
from scope_production.phases import Deferred
import plan_remedy as R


class ScopeScanFixture(AuthorityFixture):
    choose=renewal_fixture.ScopeRequestRenewal.choose
    semantic_child=transport_fixture.ScopeChildTransport.semantic_child

    def setUp(self):
        super().setUp();self.now=1000;self.children=[];self.lock_sids=[]
        self.later=dict(slice_id='LATER',order=2,kind='PR',status='TODO',title='Independent scope',
            objective='Measure an independent approved test.',expected_files=['docs/original.md'],
            expected_files_open=['the detector test'],packet_state='TO_WRITE',depends_on=[])
        self.f.plan['slices'].append(self.later);self.f.save_plan();self.e.seal()
        self.a=SimpleNamespace(root=self.state,state=self.state,repo=self.f.root,base=self.f.base,
            plan=self.f.root/'master-plan-v53.json',completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv',
            agreements=self.f.root/'packet-agreements',evidence_dir=self.f.root/'agreement-inputs',
            config=None,scope_config=None,scope_proof_catalog=None,codex_model='fake-Codex',claude_model='fake-Claude',
            plan_next_command_json=None)
        (self.state/'sup').mkdir();self.observation()

    def observation(self,level='green'):
        slots,workers={'green':(5,4),'yellow':(3,3),'red':(2,2)}[level]
        (self.state/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={self.now}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def report(self,*,normal=False):
        plan=self.plan();provider=self.provider(plan);rows={r['slice_id']:r for r in plan['slices']}
        result=[]
        for sid in ('CHILD','LATER'):
            if sid=='LATER' and normal:
                path=self.state/'plan-packets/LATER.md';path.parent.mkdir(exist_ok=True)
                path.write_text('Retained candidate bytes for actual dry-run transport.\n')
                result.append(dict(slice_id=sid,request='DRY_RUN',packet=str(path)))
            else:result.append(dict(slice_id=sid,**requests.pending(rows[sid],provider,self.state)))
        return dict(result='PACKET_REQUEST',packet_requests=result)

    def records(self,sid):
        directory=self.state/'plan-remedy-attempts'
        return {p.name:json.loads(p.read_bytes()) for p in directory.glob('*.json') if json.loads(p.read_bytes()).get('slice_id')==sid}

    def wait_child(self,argv,env,fd,root,sid,timeout):
        args=SimpleNamespace(state=self.state,measure_slice=sid,
            attempt_binding=argv[argv.index('--attempt-binding')+1],attempt_nonce=argv[argv.index('--attempt-nonce')+1])
        waiting.publish(args,Deferred('capacity',cause='capacity-wait'));return 75

    def scan(self,report,child=None,*,scheduler=False,level='green'):
        self.observation(level);real=R.reservation
        @contextlib.contextmanager
        def reserved(state,sid):
            with real(state,sid) as fd:
                self.lock_sids.append((sid,json.loads((state/'plan-remedy.lock').read_bytes())['slice_id']))
                yield fd
        def effect(argv,env,fd,root,sid,timeout,**unused_keywords):
            metadata=json.loads((self.state/'plan-remedy.lock').read_bytes())
            self.assertEqual(metadata['slice_id'],sid);self.assertEqual(metadata['status'],'running')
            self.assertEqual(os.fstat(fd).st_ino,(self.state/'plan-remedy.lock').stat().st_ino)
            with real(self.state,'competing') as competing:self.assertIsNone(competing)
            self.children.append((sid,list(argv)))
            return (child or self.wait_child)(argv,env,fd,root,sid,timeout)
        with patch.dict(os.environ,BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:self.now),\
                patch.object(R,'reservation',reserved),patch.object(R,'run_child',side_effect=effect),\
                patch.object(R.subprocess,'check_output',return_value=self.f.base+'\n'),\
                patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('no live models')) as models:
            if scheduler:
                # Actual scheduler receives the real chooser report; only chooser
                # subprocess transport is recorded, never the Scope dispatch.
                result=SimpleNamespace(returncode=0,stdout=json.dumps(report),stderr='')
                with patch('subprocess.run',return_value=result):rc=scheduled(self.a,self.a.root)
            else:rc=R.tick(report,self.a)
        models.assert_not_called()
        self.assertTrue(all(wanted==observed for wanted,observed in self.lock_sids))
        return rc


class ScopeScanFairness(ScopeScanFixture):
    def test_actual_scheduler_skips_bound_wait_and_runs_later_scope_once(self):
        report=self.choose();rows=[r for r in report['packet_requests'] if r['slice_id'] in ('CHILD','LATER')]
        self.assertEqual([r['request'] for r in rows],['SCOPE_MEASUREMENT']*2)
        self.assertEqual([r['slice_id'] for r in rows],['CHILD','LATER'])
        self.assertEqual(self.scan(dict(report,packet_requests=rows[:1])),75)
        before=self.records('CHILD');self.now+=10
        self.assertEqual(self.scan(dict(report,packet_requests=rows),scheduler=True),75)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','LATER'])
        self.assertEqual(self.records('CHILD'),before)
        self.assertTrue(all(r['attempt']==1 for r in self.records('LATER').values()))
        self.assertEqual(self.lock_sids[-2:],[('CHILD','CHILD'),('LATER','LATER')])

    def test_due_wait_attempt_stops_scan_and_preserves_same_attempt_budget(self):
        report=self.report();self.assertEqual(self.scan(dict(report,packet_requests=report['packet_requests'][:1])),75)
        self.now+=61;self.assertEqual(self.scan(report),75)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','CHILD'])
        self.assertTrue(all(r['attempt']==1 for r in self.records('CHILD').values()))
        self.assertEqual(self.records('LATER'),{})

    def test_unknown_reconciliation_is_an_action_even_when_dispatch_rc_is_zero(self):
        report=self.report();first=dict(report,packet_requests=report['packet_requests'][:1])
        self.assertEqual(self.scan(first,lambda *a:1),1);self.now+=1
        self.assertEqual(self.scan(report,lambda *a:1),0)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','CHILD'])
        self.assertIn('--reconcile-only',self.children[-1][1]);before=self.records('CHILD')
        self.assertTrue(all(r['status']=='failed' and r['attempt']==1 for r in before.values()))
        self.now+=1;self.assertEqual(self.scan(report),75)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','CHILD','LATER'])
        self.assertEqual(self.records('CHILD'),before)

    def test_failure_before_child_spends_attempt_and_stops_without_later_effect(self):
        self.a.scope_config=self.state/'bad-scope.json';self.a.scope_config.write_text('{"unknown":true}')
        self.assertEqual(self.scan(self.report()),1);self.assertEqual(self.children,[])
        self.assertTrue(all(r['status']=='failed' and r['attempt']==1 for r in self.records('CHILD').values()))
        self.assertTrue(self.records('CHILD'));self.assertEqual(self.records('LATER'),{})

    def test_actual_semantic_hold_allows_later_without_retrying_failed_review(self):
        report=self.report();first=dict(report,packet_requests=report['packet_requests'][:1])
        self.assertEqual(self.scan(first,self.semantic_child),2);self.now+=1
        before=self.records('CHILD');calls=list(self.calls)
        self.assertEqual(self.scan(report),75)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','LATER'])
        self.assertEqual(self.calls,calls);self.assertEqual(self.records('CHILD'),before)
        self.assertTrue(all(r['status']=='semantic-refusal' for r in before.values()))

    def test_stale_scope_request_cannot_fall_through_but_later_dry_run_has_own_reservation(self):
        self.later.pop('expected_files_open');self.f.save_plan();self.e.seal()
        report=self.report(normal=True);report['packet_requests'][0]['effective_slice_sha256']='0'*64
        self.assertEqual(self.scan(report,lambda *a:0),0)
        self.assertEqual([sid for sid,_ in self.children],['LATER'])
        self.assertIn('packet-dryrun.sh',self.children[0][1][1]);self.assertEqual(self.records('CHILD'),{})
        self.assertEqual(self.lock_sids,[('CHILD','CHILD'),('LATER','LATER')])

    def test_yellow_scope_pressure_does_not_starve_independent_allowed_dry_run(self):
        self.later.pop('expected_files_open');self.f.save_plan();self.e.seal()
        self.assertEqual(self.scan(self.report(normal=True),lambda *a:0,level='yellow'),0)
        self.assertEqual([sid for sid,_ in self.children],['LATER']);self.assertEqual(self.records('CHILD'),{})
        pressure=json.loads((self.state/'plan-remedy-pressure.json').read_bytes())
        self.assertFalse(pressure['CHILD:AGREEMENT']['allowed']);self.assertTrue(pressure['LATER:DRY_RUN']['allowed'])

    def test_later_scope_current_identity_is_checked_again_after_earlier_noop(self):
        report=self.report()
        for row in report['packet_requests']:row['effective_slice_sha256']='0'*64
        self.assertEqual(self.scan(report),0);self.assertEqual(self.children,[])
        self.assertEqual(self.records('CHILD'),{});self.assertEqual(self.records('LATER'),{})
        self.assertEqual(self.lock_sids,[('CHILD','CHILD'),('LATER','LATER')])

    def test_exhausted_unknown_budget_reconciles_once_then_allows_later_during_cooldown(self):
        report=self.report();first=dict(report,packet_requests=report['packet_requests'][:1])
        for attempt in range(1,4):
            self.assertEqual(self.scan(first,lambda *a:1),1);self.now+=60*attempt+1
        self.assertEqual(self.scan(report,lambda *a:1),0)
        self.assertEqual([sid for sid,_ in self.children],['CHILD']*4)
        self.assertIn('--reconcile-only',self.children[-1][1]);before=self.records('CHILD')
        self.now+=1;self.assertEqual(self.scan(report),75)
        self.assertEqual(self.children[-1][0],'LATER');self.assertEqual(self.records('CHILD'),before)
        self.assertTrue(all(row['attempt']==3 and row['status']=='failed' for row in before.values()))


class ScopePendingScan(ScopeScanFixture):
    from sup.tests.test_scope_cli_adapter import ScopeCliAdapter as _Cli
    from sup.tests.test_scope_split_renewal import SplitRenewal as _Renewal
    arguments=_Cli.arguments
    synthetic=_Cli.synthetic
    invoke=_Cli.invoke
    subdivision=_Renewal.subdivision
    split_parent=_Renewal.split_parent

    def pending(self):
        self.split_parent();self.old=(self.state/'plan-scopes/CHILD.json').read_bytes()
        self.f.base='c'*40;self.bases.add(self.f.base);self.a.base=self.f.base
        cli_args=self.arguments()
        def child(argv,env,fd,root,sid,timeout,**unused_keywords):
            self.assertEqual(sid,'CHILD')
            cli_args.attempt_binding=argv[argv.index('--attempt-binding')+1]
            cli_args.attempt_nonce=argv[argv.index('--attempt-nonce')+1]
            return self.invoke(cli_args)
        report=self.report()
        self.assertEqual(self.scan(report,child),76)
        self.assertEqual([sid for sid,_ in self.children],['CHILD'])
        self.assertEqual(len(self.calls),8);self.assertEqual(self.records('LATER'),{})
        return report

    def test_actual_pending_partition_before_and_after_due_allows_independent_scope(self):
        report=self.pending();before=self.records('CHILD');self.now+=10
        self.assertEqual(self.scan(report),75)
        self.assertEqual(self.records('CHILD'),before)
        self.now+=61;self.assertEqual(self.scan(report),75)
        self.assertEqual([sid for sid,_ in self.children],['CHILD','LATER','LATER'])
        self.assertEqual(len(self.calls),8);self.assertEqual((self.state/'plan-scopes/CHILD.json').read_bytes(),self.old)
        self.assertTrue(all(r['status']=='partition-waiting' and r['attempt']==1 and r['last_partition_check']==self.now
                            for r in self.records('CHILD').values()))

    def test_corrupt_pending_proof_is_not_a_free_skip_to_other_work(self):
        from scope_production import contract
        report=self.pending();self.now+=61
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes());p=self.provider(self.plan())
        pending=contract.record_artifact(p,action['pending']);record=contract.record_artifact(p,pending['record'])
        path=self.state/'plan-scope-artifacts'/(record['proposal']['evidence_sha256']+'.json')
        path.write_bytes(path.read_bytes()+b'tampered')
        with self.assertRaisesRegex(ValueError,'hash differ'):self.scan(report)
        self.assertEqual([sid for sid,_ in self.children],['CHILD'])
        self.assertEqual(self.records('LATER'),{});self.assertEqual(len(self.calls),8)
