"""Unit 3 production-path regressions; external effects use private fixtures."""
import argparse
from contextlib import redirect_stdout
import copy
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from sup.tests import test_agreement_producer as producer
from sup.tests import test_packet_agreement as legacy
from sup.tests import test_plan_scope as owner_scope
from sup.tests import test_plan_remedy as remedy
from sup.tests.packet_receipt_fixture import write_receipt
import integration_scope
import plan_agreement
import plan_inputs
from agreement_eligibility import eligible


class CrossStageTests(unittest.TestCase):
    def provider(self, f, directory, packet, owner):
        return SimpleNamespace(state=f.state, repo=f.root, inputs={}, owner=owner,
            agreement_directory=lambda:directory, queue_inventory=lambda:[],
            pr=lambda n:dict(body='TASK_CODE: S1',title='S1'),
            file=lambda p,missing=None:Path(p).read_bytes() if Path(p).is_file() else missing,
            api=lambda path:f.posted[int(path.rsplit('/',1)[1])])

    def test_modern_two_round_owner_scope_integration_and_tampered_intent(self):
        fixture=owner_scope.PlanScope();fixture.setUp();self.addCleanup(fixture.doCleanups)
        fixture.set_records([fixture.block()]);f=fixture.f
        f.debate_launcher(converge=2)
        result=f.produce();self.assertEqual(result['status'],'agreed',result)
        real_block=fixture.owner.block
        mocked=patch.object(fixture.owner,'block',side_effect=lambda source,*args:f.p.owner_source(source) if source=='owner:1' else real_block(source,*args))
        mocked.start();self.addCleanup(mocked.stop)
        p=self.provider(f,f.agreements,f.p.packet_path(f.slice),fixture.owner)
        with patch('plan_evidence.Provider',return_value=p), patch('plan_overlays.load_effective',return_value=fixture.plan):
            self.assertEqual(integration_scope.scope(f.state,f.root,7),fixture.paths)
        changed=copy.deepcopy(fixture.plan);changed['slices'][0]['objective']='different intent'
        with patch('plan_evidence.Provider',return_value=p), patch('plan_overlays.load_effective',return_value=changed):
            with self.assertRaisesRegex(ValueError,'intent differs|debate slice differs'):
                integration_scope.scope(f.state,f.root,7)
        fixture.set_records([fixture.block(),fixture.block(fixture.question(['docs/other.md']),second=1)])
        with patch('plan_evidence.Provider',return_value=p), patch('plan_overlays.load_effective',return_value=fixture.plan):
            with self.assertRaises(ValueError):integration_scope.scope(f.state,f.root,7)

    def test_genuine_no_debate_integration_does_not_need_a_modern_slice(self):
        f=legacy.AgreementTests();f.setUp();self.addCleanup(f.tearDown)
        state=f.root/'state';(state/'plan-packets').mkdir(parents=True)
        (state/'plan-packets/S1.md').write_bytes(f.installed.read_bytes())
        adapter=SimpleNamespace(state=state,root=f.root,posted={1:f.posted})
        p=self.provider(adapter,f.root,f.installed,SimpleNamespace(block=lambda source:'S1: do this exact task',
                                                                blocks=lambda:[]))
        with patch('plan_evidence.Provider',return_value=p), patch('plan_overlays.load_effective',side_effect=AssertionError('legacy needs no fabricated plan')):
            self.assertEqual(integration_scope.scope(state,f.root,7),['docs/x.md'])
        intent=dict(slice_id='S1',row='R1',title='fixture',objective='objective of S1',packet_state='EXISTING_NEEDS_AMEND')
        f.inputs['roadmap_row']={k:intent[k] for k in ('slice_id','row','title')}
        legacy.doc(f.d/'inputs.md',f.inputs);f.ihash=legacy.pa.sha(f.d/'inputs.md')
        for agent in ('Codex','Claude'):
            meta,body=legacy.pa.document(f.d/(agent.lower()+'-position.md'))
            meta['inputs_sha256']=f.ihash;legacy.doc(f.d/(agent.lower()+'-position.md'),meta,body)
            cfgpath=f.d/(agent.lower()+'-isolation/config.json');cfg=json.loads(cfgpath.read_text())
            cfg['position']['inputs_sha256']=f.ihash;cfgpath.write_text(json.dumps(cfg));f.reseal(agent)
        (f.d/'candidate-packet.md').write_bytes(f.installed.read_bytes());f.reconcile()
        with self.assertRaisesRegex(ValueError,'amendment requires'):
            plan_agreement.check(p,intent,f.installed,legacy.BASE)

    def test_amend_real_chooser_remedy_cli_producer_then_admit_without_marker(self):
        f=producer.ProducerTests();f.setUp();self.addCleanup(f.doCleanups)
        f.slice['packet_state']='EXISTING_NEEDS_AMEND';f.debate_launcher(converge=2)
        packet=f.p.packet_path(f.slice);packet.parent.mkdir();packet.write_bytes(f.fixture.installed.read_bytes())
        write_receipt(f.state,packet)
        from sup.tests import test_owner_ledger_chain as owner_fixture
        from plan_owner import Owner
        seed=owner_fixture.OwnerChain();seed.setUp()
        plan=dict(seed.plan,slices=[f.slice])
        ledger=f.root/'ledger';ledger.write_text(seed.ledger)
        chain=f.root/'chain';chain.write_text(seed.text)
        checkpoint=f.root/'chain.checkpoint.json'
        owner_fixture.CHAIN.record_checkpoint(checkpoint,seed.rows[-1][3],'chat:cross-stage-fixture')
        owner=Owner(plan,ledger.read_text,chain.read_text,
                    expected_head=lambda:owner_fixture.CHAIN.checkpoint_head(checkpoint),state=f.state)
        original_block=owner.block
        # The existing producer proof uses owner:1; only that historical fixture
        # reference is adapted. Chained routing/current Owner stay real.
        reference=patch.object(owner,'block',side_effect=lambda source,*args:
            f.p.owner_source(source) if source=='owner:1' else original_block(source,*args))
        reference.start();self.addCleanup(reference.stop)
        p=self.provider(f,f.agreements,packet,owner)
        env=legacy.PN.Env(f.state,[],[],lambda n:False,lambda b:0,
            legacy.Base.phash,lambda sid,paths:(0,'RESULT: CLEAR (fixture)'))
        env.agreement=lambda s,path,base:plan_agreement.check(p,s,path,base)
        first=legacy.PN.evaluate(plan,[],env)
        self.assertEqual(first['packet_requests'][0]['request'],'AMEND',first)
        self.assertTrue(eligible(first['packet_requests'][0],f.slice,f.state))
        evidence=f.root/'evidence';evidence.mkdir();(evidence/'S1.json').write_text(json.dumps(f.evidence))
        args=argparse.Namespace(root=producer.SUP.parent,state=f.state,repo=f.root,plan=f.root/'plan.json',
            completions=f.root/'completions',evidence_dir=evidence,agreements=f.agreements,ledger=ledger,chain=chain)
        args.plan.write_text(json.dumps(plan))
        def dryrun(path):write_receipt(f.state,path)
        f.p.dry_run=dryrun
        spec=importlib.util.spec_from_file_location('unit3_cli',producer.SUP/'agreement-producer.py')
        cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
        def child(command,*unused,**unused_keywords):
            real_run=subprocess.run
            def choose(cmd,*a,**kw):
                if cmd!=['unit3-chooser']:return real_run(cmd,*a,**kw)
                report=legacy.PN.evaluate(plan,[],env,agreement_report=True)
                return SimpleNamespace(returncode=0,stdout=json.dumps(report))
            argv=command[1:]+['--config',str(f.root/'none'),'--plan-next-command-json','["unit3-chooser"]']
            with patch.object(cli,'Producer',return_value=f.p), patch.object(cli,'Owner',return_value=owner), patch.object(cli.subprocess,'run',side_effect=choose), patch.object(cli.sys,'argv',argv),redirect_stdout(io.StringIO()):
                return cli.main()
        with patch.dict(os.environ,{'BALOOT_LOG':str(f.root/'remedy.log'),'OWNER_CHAIN_CHECKPOINT':str(checkpoint)}),patch('plan_overlays.load_effective',return_value=plan), patch('agreement_inputs.generate',return_value={}), patch.object(remedy.R,'load_allowed',return_value=True), patch('agreement_producer_parts.remedy_pressure.recovery_capacity',return_value=True), patch.object(remedy.R.subprocess,'check_output',return_value=f.p.base+'\n'), patch.object(remedy.R,'run_child',side_effect=child):
            self.assertEqual(remedy.R.tick(first,args),0)
        self.assertEqual(owner.blocks(),[(r[1],json.loads(r[4])) for r in seed.rows])
        self.assertNotIn('AMENDED_FOR_PLAN:',packet.read_text())
        self.assertEqual(legacy.PN.evaluate(plan,[],env)['result'],'ADMIT')
        self.assertTrue((f.agreements/'S1/candidate-packet.md').is_file())


class FollowupTests(unittest.TestCase):
    def test_producer_refresh_failure_is_reported_and_next_slice_runs(self):
        f=remedy.RemedyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.request('AGREEMENT');f.request('AGREEMENT',2);f.evidence();f.evidence(2)
        plan=dict(slices=f.slices)
        spec=importlib.util.spec_from_file_location('unit3_refresh_cli',producer.SUP/'agreement-producer.py')
        cli=importlib.util.module_from_spec(spec);spec.loader.exec_module(cli)
        command=['agreement-producer.py','--next','3','--state',str(f.a.state),'--base',f.base,
            '--evidence-dir',str(f.a.evidence_dir),'--config',str(f.a.root/'none'),
            '--agreements',str(f.a.agreements),'--ledger',str(f.a.ledger),'--chain',str(f.a.chain)]
        report=dict(f.report,first_executable=f.report['packet_requests'][0])
        worker=Mock();worker.produce.return_value=dict(status='agreed')
        output=io.StringIO()
        children=[]
        verified_sources=[]
        def verified_source(primary,sid,base,selected,state,repo,tasks,owner,context):
            # This scheduler unit already replaces Producer and the input
            # generator. Record its source-verification boundary explicitly;
            # the actual verifier is covered by the connected source tests.
            self.assertEqual(sid,'X2');self.assertEqual(base,f.base)
            self.assertEqual(selected,plan);self.assertEqual(state,f.a.state)
            self.assertIs(owner,f.owner)
            self.assertEqual(context['ledger'],f.a.ledger)
            self.assertEqual(context['chain'],f.a.chain)
            self.assertTrue(callable(primary))
            verified_sources.append(sid)
            return primary
        def child(argv,*unused,**unused_keywords):
            children.append(argv)
            # Exercise the real per-slice CLI, but never execute a process or
            # model: every effect is intercepted by this existing fixture.
            with patch.object(cli.sys,'argv',argv[1:]):
                return cli.main()
        with patch.object(cli,'ROOT',f.a.root),patch.object(cli,'Producer',return_value=worker),patch.object(cli,'Owner',return_value=f.owner),patch.object(cli.sys,'argv',command),patch.object(cli.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(report))),patch('agreement_inputs.generate',side_effect=[ValueError('symlinked manifest'),{},{}]),patch.object(remedy.R,'run_child',side_effect=child),patch('agreement_producer_parts.task_context.live',side_effect=verified_source),redirect_stdout(output):
            # A refused earlier input is recorded; one later runnable request
            # succeeds through the shared scheduler in this tick.
            self.assertEqual(cli.main(),0)
        self.assertEqual(verified_sources,['X2'])
        self.assertIn('X1: AGREEMENT INPUTS ERROR symlinked manifest',f.logs())
        self.assertEqual(len(children),1);self.assertEqual(children[0][children[0].index('--slice-id')+1],'X2')
        rows=json.loads(output.getvalue());self.assertEqual([r['status'] for r in rows],['agreed'])
        worker.produce.assert_called_once();self.assertEqual(worker.produce.call_args.args[0]['slice_id'],'X2')
        records=[json.loads(path.read_text()) for path in (f.a.state/'plan-remedy-attempts').glob('*.json')]
        self.assertTrue(records);self.assertTrue(all(r['slice_id']=='X2' and r['status']=='succeeded' for r in records))

    def test_shared_scheduler_preserves_resolved_cli_adapters_and_models(self):
        from agreement_producer_parts import scheduling
        f=remedy.RemedyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.request('AGREEMENT');f.evidence();f.a.count=1;f.a.base=f.base
        expected={'config':str(f.a.root/'explicit-config'),'codex_model':'fixture-codex','claude_model':'fixture-claude'}
        for name in ('position','review','publish','comment','dry_run','plan_next'):
            expected[name+'_command_json']=json.dumps(['fixture-'+name,'argument with spaces'])
        for name,value in expected.items():setattr(f.a,name,value)
        report=dict(f.report,result='AGREEMENT_REPORT',ready=[])
        with patch.object(scheduling.subprocess,'run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(report))),patch('agreement_inputs.generate',return_value={}):
            self.assertEqual(scheduling.scheduled(f.a,f.a.root),0)
        f.child.assert_called_once();command=f.child.call_args.args[0]
        for name,value in expected.items():
            flag='--'+name.replace('_','-');self.assertEqual(command[command.index(flag)+1],value)
        self.assertEqual(command[command.index('--base')+1],f.base)
        self.assertIn('--slice-id',command);self.assertNotIn('--next',command)

    def test_refresh_failure_does_not_starve_later_dryrun(self):
        f=remedy.RemedyTests();f.setUp();self.addCleanup(f.doCleanups)
        f.request('AGREEMENT');f.evidence();f.request('DRY_RUN',2)
        with patch('agreement_inputs.generate',side_effect=ValueError('symlinked manifest')):
            self.assertEqual(f.run_tick(),0)
        f.child.assert_called_once();self.assertEqual(f.child.call_args.args[4],'X2')
        self.assertIn('INPUTS ERROR symlinked manifest',f.logs())

    def test_direct_packet_alert_survives_inventory_until_removed(self):
        f=remedy.RemedyTests();f.setUp();self.addCleanup(f.doCleanups)
        packet=f.a.state/'direct.md';packet.write_text('EXPECTED_FILES: unclear prose\n')
        self.assertIsNotNone(plan_inputs.queue_scope(f.a.state,packet,packet.read_text())[1])
        plan_inputs.queue_inventory(f.a.state)
        self.assertEqual(len(plan_inputs.quarantine_alerts(f.a.state)),1)
        packet.unlink();plan_inputs.queue_inventory(f.a.state)
        self.assertFalse(plan_inputs.quarantine_alerts(f.a.state))
