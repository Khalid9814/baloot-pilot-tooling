"""Hosted actual chooser -> reserved remedy routing; only Git/child transport faked."""
import copy
import json
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from sup.tests import test_issue02_effective_inputs as effective_fixture
from sup.tests.test_plan_enforcement import PN
from agreement_producer_parts.input_context import bind,options
from plan_completion import Completion
from plan_evidence import Provider
from plan_overlays import load_effective
import agreement_sources as sources
import plan_remedy as R


class ScopeRequestPipeline(unittest.TestCase):
    def setUp(self):
        self.e=effective_fixture.EffectiveInputs();self.e.setUp();self.addCleanup(self.e.doCleanups)
        self.f=self.e.f;self.state=self.e.state
        self.f.row.update(kind='PR',status='TODO',packet_state='TO_WRITE',depends_on=[],
                          expected_files_open=['source detector tests'],title='Scope fixture')
        self.f.plan['execution_policy']['completion_records']=True
        self.f.save_plan();self.e.ledger([])
        (self.f.root/'plan-completions.tsv').unlink()
        (self.f.root/'sup').mkdir();(self.state/'plan-packets').mkdir()
        self.packet=self.state/'plan-packets/S1.md'
        self.a=SimpleNamespace(root=self.f.root,state=self.state,repo=self.f.root,base=self.f.base,
            plan=self.f.root/sources.V53_FILE,completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv',
            config=None,scope_config=None,scope_proof_catalog=None,codex_model='fixture',claude_model='fixture')
        def git(provider,*args):
            if args==('rev-parse','origin/main^{commit}'):
                provider.inputs['git:'+json.dumps(args)]=json.dumps(dict(returncode=0,stdout=self.f.base+'\n',stderr='')).encode()
                return SimpleNamespace(returncode=0,stdout=self.f.base+'\n',stderr='')
            raise AssertionError('unexpected fixture Git read '+repr(args))
        p=patch.object(Provider,'git',git);p.start();self.addCleanup(p.stop)
        p=patch.dict(os.environ,BALOOT_HOST='khalidWorks');p.start();self.addCleanup(p.stop)
        self.load('green')

    def load(self,level):
        slots,workers={'green':(5,4),'red':(2,2)}[level];now=int(time.time())
        (self.state/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={now}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')

    def effective(self):
        return load_effective(self.a.plan,self.state,self.a.repo,self.a.completions,context=options(self.a))

    def choose(self,plan=None):
        plan=plan or self.effective()
        p=bind(Provider(plan,self.state,self.f.root,merged=[],open_prs=[]),self.f.root,context=options(self.a))
        env=PN.Env(self.state,[],[],lambda n:False,lambda b:0,lambda p:'unused',lambda *a:(0,''))
        env.completion=Completion(plan,[],p)
        return PN.evaluate(plan,[],env)

    def tick(self,report):
        with patch.object(R,'run_child',return_value=1) as child,patch('isolate_parts.scope_runner.invoke') as model,\
                patch.object(R.subprocess,'check_output',return_value=self.f.base+'\n'):
            rc=R.tick(report,self.a)
            model.assert_not_called()
            return rc,child

    def test_missing_and_partial_packet_reach_typed_stage_and_keep_originals(self):
        for present in (False,True):
            with self.subTest(partial=present):
                # Clear only the synthetic transport receipt to isolate cases.
                directory=self.state/'plan-remedy-attempts'
                if directory.exists():
                    for path in directory.glob('*.json'):path.unlink()
                if present:self.packet.write_bytes(b'OBJECTIVE: partial candidate, not authority\n')
                else:self.packet.unlink(missing_ok=True)
                before=self.packet.read_bytes() if present else None
                report=self.choose();request=report['packet_requests'][0]
                self.assertEqual(request['request'],'SCOPE_MEASUREMENT')
                self.assertEqual(request['source_sha256'],self.f.digest)
                rc,child=self.tick(report);self.assertEqual(rc,1);child.assert_called_once()
                argv=child.call_args.args[0];self.assertIn('--measure-slice',argv)
                self.assertIn('--attempt-binding',argv);self.assertIn('--attempt-nonce',argv)
                self.assertEqual(self.packet.read_bytes() if self.packet.exists() else None,before)

    def test_unknown_and_supervisor_requests_never_launch_models(self):
        report=self.choose()
        for request in ('UNKNOWN','PLAN_FIX','MATERIALIZE','REMEASURE'):
            modified=copy.deepcopy(report);modified['packet_requests'][0]['request']=request
            _,child=self.tick(modified);child.assert_not_called()
        self.assertFalse(self.packet.exists())

    def test_source_packet_path_and_owner_refusal_cannot_issue_measurement(self):
        for source in ('../outside','baloot-state/../outside'):
            plan=self.effective();plan['slices'][0]['packet_source']=source
            report=self.choose(plan)
            self.assertFalse(any(r['request']=='SCOPE_MEASUREMENT' for r in report['packet_requests']))
        outside=self.f.root/'outside';outside.write_bytes(b'preserved')
        self.packet.symlink_to(outside)
        self.assertEqual(self.choose()['packet_requests'][0]['request'],'PLAN_FIX')
        self.packet.unlink();self.assertEqual(outside.read_bytes(),b'preserved')
        block='- 2026-11-12T00:00:02Z OWNER chat PLAN-SCOPE S1 Question: «Approve plan scope for S1 EXPECTED_FILES: ["docs/original.md"]?» Answer verbatim: «no»'
        self.e.ledger([block]);report=self.choose()
        self.assertFalse(any(r['request']=='SCOPE_MEASUREMENT' for r in report['packet_requests']))

    def test_unapproved_effective_json_and_invalid_scope_record_are_not_authority(self):
        plan=self.effective();plan['slices'][0]['objective']='unapproved override'
        report=self.choose(plan)
        self.assertEqual(report['packet_requests'][0]['request'],'PLAN_FIX')
        directory=self.state/'plan-scopes';directory.mkdir()
        (directory/'S1.json').write_text('{"proposal": {}, "reviews": []}')
        report=self.choose()
        self.assertFalse(any(r['request']=='SCOPE_MEASUREMENT' for r in report['packet_requests']))

    def test_current_identity_or_need_changes_rerun_without_packet_effect(self):
        report=self.choose();self.packet.write_bytes(b'preserved partial candidate\n');before=self.packet.read_bytes()
        forged=copy.deepcopy(report);forged['packet_requests'][0]['effective_slice_sha256']='0'*64
        _,child=self.tick(forged);child.assert_not_called()
        # A new approved source snapshot resolves the need before consumption.
        self.f.row.pop('expected_files_open');self.f.save_plan();self.e.ledger([])
        _,child=self.tick(report);child.assert_not_called()
        self.assertEqual(self.packet.read_bytes(),before)

    def test_fresh_capacity_blocks_typed_request_before_child(self):
        report=self.choose();self.load('red')
        rc,child=self.tick(report);self.assertEqual(rc,0);child.assert_not_called()
        self.assertFalse(self.packet.exists())

    def test_owner_revocation_after_request_is_rechecked_before_child(self):
        report=self.choose();self.packet.write_bytes(b'preserved partial candidate')
        block='- 2026-11-12T00:00:02Z OWNER chat PLAN-SCOPE S1 Question: «Approve plan scope for S1 EXPECTED_FILES: ["docs/original.md"]?» Answer verbatim: «no»'
        self.e.ledger([block]);_,child=self.tick(report);child.assert_not_called()
        self.assertEqual(self.packet.read_bytes(),b'preserved partial candidate')

    def test_scheduler_keeps_typed_request_without_making_it_packet_eligible(self):
        from agreement_producer_parts.scheduling import scheduled
        from agreement_eligibility import eligible
        report=self.choose();request=report['packet_requests'][0]
        self.assertFalse(eligible(request,self.f.row,self.state))
        self.a.plan_next_command_json='["offline-chooser"]'
        self.a.scope_proof_catalog=self.state/'offline-full-proof-catalog.json'  # mock child transport; no live fallback
        with patch('subprocess.run',return_value=SimpleNamespace(returncode=0,stdout=json.dumps(report),stderr='')):
            with patch.object(R,'run_child',return_value=1) as child,patch('isolate_parts.scope_runner.invoke') as model,\
                patch.object(R.subprocess,'check_output',return_value=self.f.base+'\n'):
                self.assertEqual(scheduled(self.a,self.f.root),1)
                child.assert_called_once();model.assert_not_called()
        self.assertFalse(self.packet.exists())
