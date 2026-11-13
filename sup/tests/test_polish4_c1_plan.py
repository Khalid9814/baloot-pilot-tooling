"""Cross-row c1 production boundary regressions; all evidence fixture-local."""
from sup.tests.packet_receipt_fixture import write_receipt
import argparse
import copy
import json
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import test_plan_enforcement as chooser
from sup.tests import test_enforce_0c as f
from sup.tests import owner_fixture
from plan_evidence import Provider
from plan_completion import Completion
from plan_owner import Owner
from plan_heavy import light_basis
from plan_overlays import apply
from plan_records import sha
import merge_enforcement
PN=chooser.PN


class PlanCrossRows(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'state';self.state.mkdir()
        # db89728 persists/clears override diagnostics even for refused plans.
        (self.root/'baloot-state').mkdir()
        pilot=patch.object(PN,'PILOT',self.root);pilot.start();self.addCleanup(pilot.stop)
        self.p=object.__new__(Provider);self.p.state=self.state;self.p.inputs={};self.p.memo={}

    def packet(self,body):
        path=self.state/'plan-packets/S.md';path.parent.mkdir(exist_ok=True);path.write_text('TASK_CODE: S\n'+body+'\nSAFETY_CHECK: exact scope\n');return path

    def test_G003_canonical_retained_multiline_and_conflict(self):
        self.packet('EXPECTED_FILES:\n- `apps/api/a.ts`\n- `docs/a.md`')
        self.assertEqual(set(self.p.packet_paths('S')),{'apps/api/a.ts','docs/a.md'})
        (self.state/'priority-task.taken-1.md').write_text('TASK_CODE: S\nEXPECTED_FILES: ["other.ts"]\n')
        with self.assertRaises(ValueError):self.p.packet_paths('S')

    def test_G003_invalid_retained_scope_is_not_silently_ignored(self):
        for body in ['EXPECTED_FILES: ["../outside.ts"]','EXPECTED_FILES: ["a.ts", "a.ts"]','EXPECTED_FILES: ["a.ts"]\nEXPECTED_FILES: ["b.ts"]']:
            self.packet(body)
            with self.subTest(body=body),self.assertRaises(ValueError):self.p.packet_paths('S')

    def test_G027_latest_scope_authority_shared_with_completion(self):
        env=owner_fixture.write(self.root)
        plan=json.loads((self.root/'plan.json').read_text())
        owner=Owner(plan,(self.root/'ledger').read_text,(self.root/'chain.tsv').read_text)
        pr=dict(title='safe (SAFE)',head=dict(sha='a'*40,ref='safe'),user=dict(login='worker'))
        self.assertTrue(light_basis(owner,pr,[]))
        extra='- 2026-11-12T00:00:00Z OWNER chat LIGHT-GATE Question: «(20a) stop all light gates?» Answer verbatim: «نعم»\n'
        owner_fixture.write(self.root,extra)
        self.assertFalse(light_basis(owner,pr,[]))
        self.assertFalse(light_basis(owner,pr,None))

    def test_G027_exclusion_loader_is_regular_and_missing_policy_never_waives(self):
        self.assertIsNone(self.p.exclusion_policy())
        path=self.state/'no-light-gate-codes';path.write_text('SERVER-SPLIT\n')
        self.assertEqual(self.p.exclusion_policy(),['SERVER-SPLIT'])
        path.unlink();path.symlink_to(self.root/'policy');(self.root/'policy').write_text('')
        self.assertIsNone(self.p.exclusion_policy())
        path.unlink();path.mkdir();self.assertIsNone(self.p.exclusion_policy())

    def test_G028_merge_environment_authenticates_before_live_inputs(self):
        path=self.root/'plan.json';plan=dict(slices=[chooser.sl('S',1)],authority=dict(status='REJECTED'),execution_policy={})
        path.write_text(json.dumps(plan));a=argparse.Namespace(plan=str(path),state=str(self.state),repo=str(self.root))
        with patch.object(PN,'TASKS',self.root),patch.object(PN,'real_env') as live:
            with self.assertRaises(ValueError):merge_enforcement.plan_environment(a,plan,pn=PN)
            live.assert_not_called()

    def test_G005_explicit_fetched_PR_identity_survives_empty_provider_inventory(self):
        from sup.tests.ci_fixture import install
        head='a'*40;checks=install(self.state,head)
        self.p.merged=[];self.p.open_prs=[]
        def api(path,**kwargs):
            if path=='pulls/7':return dict(number=7,title='fix (S)',head=dict(sha=head))
            if path=='rules/branches/main':return [dict(type='required_status_checks',parameters=dict(required_status_checks=[dict(context='quality')]))]
            raise AssertionError(path)
        self.p.api=api;self.p.pr(7)
        with patch('plan_evidence.subprocess.run',return_value=subprocess.CompletedProcess([],0,checks.encode(),b'')):
            self.assertTrue(self.p.ci_green(head))

    def test_G028_replacement_cannot_downgrade_pinned_receipt_contract(self):
        plan=dict(version='v53',slices=[chooser.sl('S',1)],authority=dict(status='APPROVED'),
                  enforcement_status='VERIFIED',execution_policy={},_source_sha256='a'*64)
        with patch.object(PN,'TASKS',self.root),patch.object(PN,'verify_receipt',return_value=[]):
            self.assertTrue(PN.executable_problems(plan,self.root/'missing-receipt',[]))
        plan.pop('version');receipt=self.root/'receipt';receipt.write_text('{}')
        with patch.object(PN,'TASKS',self.root),patch.object(PN,'verify_receipt',return_value=[]):
            self.assertTrue(PN.executable_problems(plan,receipt,[]))

    def test_G028_legacy_version_and_text_cannot_authorize_unapproved_source(self):
        tool=self.root/'tool.py';tool.write_text('fixture source')
        receipt=self.root/'receipt.md'
        receipt.write_text('\n'.join(['STATUS: FINAL','PILOT_COMMIT: '+'a'*40,
            'PILOT_FILE_SHA256: '+PN.sha256_file(tool)+' '+str(tool),
            *['CASE_'+case+': PASS arbitrary prose' for case in PN.CASES],
            'INDEPENDENT_REVIEWER: arbitrary name'])+'\n')
        plan=dict(version='v5',slices=[chooser.sl('S',1)],authority=dict(status='APPROVED'),
                  enforcement_status='VERIFIED',execution_policy={},_source_sha256='f'*64)
        with patch.object(PN,'TASKS',self.root):
            self.assertTrue(PN.executable_problems(plan,receipt,[tool]))
        path=self.root/'plan.json';path.write_text(json.dumps(plan))
        a=argparse.Namespace(plan=str(path),state=str(self.state),repo=str(self.root),receipt=str(receipt))
        with patch.object(PN,'TASKS',self.root),patch.object(PN,'real_env') as live:
            with self.assertRaises(ValueError):merge_enforcement.plan_environment(a,plan,pn=PN)
            live.assert_not_called()

    def test_G028_modern_receipt_cannot_reuse_superseded_plan_approval(self):
        import plan_receipt
        from types import SimpleNamespace
        receipt=self.root/'receipt.json';receipt.write_text(json.dumps(dict(plan_approval='ledger:2026-11-11T08:05:41Z#L1')))
        approval='- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 '+plan_receipt.APPROVED+' Answer verbatim: «اعتمد الخطة»'
        def current(*args):raise ValueError('owner evidence superseded by a later chained decision')
        owner=SimpleNamespace(block=lambda reference:approval,current=current)
        with patch.object(plan_receipt,'verify',return_value=[]):
            self.assertTrue(plan_receipt.executable(dict(_source_sha256=plan_receipt.APPROVED),receipt,[],owner,None,None))

    def test_G028_policy_uses_same_authenticated_plan_as_completion(self):
        from types import SimpleNamespace
        untrusted=dict(slices=[],execution_policy={'freeze':False})
        authenticated=dict(slices=[],execution_policy={'freeze':True})
        completion=SimpleNamespace(plan=authenticated,identity_for=lambda pr:'S',done=lambda sid:False,
            freeze_exception=lambda pr:None,merge_ready=lambda pr:True)
        env=SimpleNamespace(completion=completion,started=set(),round3_failed=False)
        with patch('enforce_plan.load',return_value=untrusted),patch.object(merge_enforcement,'plan_environment',return_value=env),\
             patch.object(merge_enforcement,'candidate'),patch.object(merge_enforcement,'policy_gate') as policy:
            self.assertEqual(merge_enforcement.main(['merge','--pr','7','--state',str(self.state),'--repo',str(self.root),'--plan',str(self.root/'plan')]),0)
            self.assertIs(policy.call_args.args[0],authenticated)

    def scope(self):
        fx=f.Core();fx.setUp();p=fx.p
        s=f.slice_('S',kind='PR',expected_files=['apps/api/prisma/migrations/<ts>/migration.sql']);plan=dict(slices=[s],_source_sha256='b'*64)
        payload=dict(kind='SCOPE_RESOLUTION',slice_id='S',objective=s['objective'],source_sha256='b'*64,base='a'*40,
                     expected_files=['apps/api/prisma/migrations/20261112/migration.sql'],packet_sha256='c'*64,
                     author=dict(agent='supervisor',instance='scope-writer'))
        proposal=p.save('scope',payload);reviews=[]
        for agent in ('Claude','Codex'):
            reviews.append(p.save(agent,dict(outcome='PASS',slice_id='S',sha256=proposal['evidence_sha256'],head='a'*40,objective=s['objective'],
                                            reviewer=dict(agent=agent,model='fixture',instance=agent))))
        p.scope_proposals=lambda:[dict(proposal=proposal,reviews=reviews)]
        return plan,p,payload

    def test_G035_reviewed_hash_bound_effective_scope(self):
        plan,p,payload=self.scope();original=copy.deepcopy(plan)
        effective=apply(plan,[],p)
        self.assertEqual(effective['slices'][0]['expected_files'],payload['expected_files'])
        self.assertEqual(plan,original)
        self.assertEqual(effective['slices'][0]['scope_resolution']['packet_sha256'],'c'*64)
        for field,value in [('objective','other'),('source_sha256','d'*64),('expected_files',['../bad'])]:
            changed=dict(payload,**{field:value});p.save('scope',changed)
            with self.subTest(field=field):self.assertIn('scope_resolution_problem',apply(plan,[],p)['slices'][0])

    def test_G035_completion_uses_reviewed_scope_and_packet_identity(self):
        plan,p,payload=self.scope();effective=apply(plan,[],p);s=effective['slices'][0]
        fx=f.Core();fx.setUp();pr,_=fx.pr_fixture(s)
        fx.p.paths=payload['expected_files'];fx.p.packet_scopes=lambda code,expected_digest=None:[(payload['expected_files'],'c'*64)]
        self.assertTrue(Completion(effective,[],fx.p).done('S'))
        fx.p.packet_scopes=lambda code,expected_digest=None:[(payload['expected_files'],'e'*64)]
        self.assertFalse(Completion(effective,[],fx.p).done('S'))
        fx.p.paths=['other.ts'];self.assertFalse(Completion(effective,[],fx.p).done('S'))

    def test_G035_scope_cannot_use_edited_or_missing_reviews(self):
        plan,p,payload=self.scope();p.raw['Claude']=b'{}'
        self.assertIn('scope_resolution_problem',apply(plan,[],p)['slices'][0])

    def test_G035_bad_resolution_blocks_only_its_slice(self):
        plan,p,payload=self.scope();plan['slices'].append(f.slice_('OTHER',kind='PR',order=2))
        p.raw['Claude']=b'{}';effective=apply(plan,[],p)
        self.assertIn('scope_resolution_problem',effective['slices'][0])
        self.assertNotIn('scope_resolution_problem',effective['slices'][1])
        self.assertEqual(effective['slices'][1],plan['slices'][1])

    def test_G035_malformed_reviewer_holds_only_its_scope(self):
        plan,p,payload=self.scope();record=p.scope_proposals()[0]
        record['reviews'][0]=p.save('bad-review',dict(reviewer=None))
        p.scope_proposals=lambda:[record]
        effective=apply(plan,[],p)
        self.assertIn('scope_resolution_problem',effective['slices'][0])

    def test_G035_reviewed_current_packet_supersedes_retained_old_scope(self):
        current=self.packet('EXPECTED_FILES: ["apps/web/[roomId]/page.tsx"]')
        old=self.state/'priority-task.taken-old.md';old.write_text('TASK_CODE: S\nEXPECTED_FILES: ["old.ts"]\n')
        digest=sha(current.read_bytes())
        self.assertEqual(self.p.packet_scopes('S',expected_digest=digest),[(['apps/web/[roomId]/page.tsx'],digest)])
        with self.assertRaises(ValueError):self.p.packet_paths('S')
        s=f.slice_('S',kind='PR',expected_files=['apps/web/[roomId]/page.tsx'],scope_resolution=dict(packet_sha256=digest))
        fx=f.Core();fx.setUp();fx.pr_fixture(s);fx.p.paths=s['expected_files'];fx.p.packet_scopes=self.p.packet_scopes
        self.assertTrue(Completion(dict(slices=[s]),[],fx.p).done('S'))

    def test_G034_ruleset_branch_requires_explicit_option(self):
        p=f.Provider();s=f.slice_('OWN-RULESET-18533694',kind='OWNER')
        row=f.rec(s['slice_id'],kind='OWNER');p.owner.answers[s['slice_id']]=dict(answer='نعم',**{'class':'a'})
        self.assertFalse(Completion(dict(slices=[s]),[row],p).done(s['slice_id']))
        for answer in ('a','b','(a)','(b)','أ','ب'):
            p.owner.answers[s['slice_id']]['answer']=answer
            self.assertTrue(Completion(dict(slices=[s]),[row],p).done(s['slice_id']),answer)

    def test_G034_untaken_branches_close_owner_and_execution(self):
        p=f.Provider();s=f.slice_('OWN-BETA-ENV',kind='OWNER')
        rows=[f.rec(s['slice_id'],kind='OWNER')];p.owner.answers[s['slice_id']]=dict(answer='staging',**{'class':'a'})
        for code in ('OWN-BETA-PROD-BRANCH','OWN-BETA-PROD-SETUP','OWN-BETA-PROD-S-DEPLOY'):
            for tail in ('','-EXECUTED'):
                child=f.slice_(code+tail,kind='CHECK' if tail else 'OWNER',conditional_on=s['slice_id'])
                self.assertTrue(Completion(dict(slices=[s,child]),rows,p).done(child['slice_id']),child)
        rules=f.slice_('OWN-RULESET-18533694',kind='OWNER')
        p.owner.answers[rules['slice_id']]=dict(answer='a',**{'class':'a'})
        for code in ('TASKFLOW-RULESET-AMEND','OWN-MERGE-TASKFLOW-RULESET-AMEND','OWN-MERGE-TASKFLOW-RULESET-AMEND-EXECUTED'):
            child=f.slice_(code,kind='PR',conditional_on=rules['slice_id'])
            self.assertTrue(Completion(dict(slices=[rules,child]),[f.rec(rules['slice_id'],kind='OWNER')],p).done(code))
        s=f.slice_('OWN-SANDBOX-POLICY',kind='OWNER');rows=[f.rec(s['slice_id'],kind='OWNER')]
        p.owner.answers[s['slice_id']]=dict(answer='no reset',**{'class':'a'})
        child=f.slice_('BETA-RESET-TOOL',kind='PR',conditional_on=s['slice_id'])
        self.assertTrue(Completion(dict(slices=[s,child]),rows,p).done(child['slice_id']))


class SplitSelection(chooser.Base):
    def test_G036_split_parent_never_executable_before_between_after_children(self):
        parent=chooser.sl('P',1,split_children=['A','B']);a=chooser.sl('A',2);b=chooser.sl('B',3)
        for s in (parent,a,b):self.packet(s)
        for done in (set(),{'A'},{'A','B'}):
            self.merged=[(i+1,'done ('+code+')') for i,code in enumerate(sorted(done))]
            out=self.run_plan([parent,a,b]);self.assertNotEqual(out.get('slice',{}).get('slice_id'),'P',out)
            if len(done)<2:self.assertEqual(out['slice']['slice_id'],'A' if not done else 'B')

    def test_G035_effective_scope_reaches_packet_overlap_and_admission(self):
        s=chooser.sl('S',1,expected_files=['src/<module>.ts'])
        concrete=['src/resolved.ts'];packet=self.packet(s,ef=concrete)
        s=dict(s,expected_files=concrete,scope_resolution=dict(packet_sha256=sha(packet.read_bytes()),base=chooser.BASE))
        out=self.run_plan([s]);self.assertEqual(out['result'],'ADMIT',out)
        self.assertEqual(out['slice']['expected_files'],concrete)
        self.assertEqual(self.overlap_calls,[('S',concrete)])
        packet.write_text(packet.read_text().replace('SAFETY_CHECK:','CHANGED: yes\nSAFETY_CHECK:'))
        write_receipt(self.state,packet,self.phash(packet))
        self.assertNotEqual(self.run_plan([s])['result'],'ADMIT')
