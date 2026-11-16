"""Focused b2 production predicates. Offline; consumed by enforcement-selftest discovery."""
from sup.tests.packet_receipt_fixture import write_receipt
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import test_audit8_owner_override as override
from sup.tests import test_enforce_0c as f
from sup.tests import test_plan_enforcement as chooser
from plan_completion import Completion
from plan_locks import Locks
from sup.tests.plan_lock_fixture import bind as bind_locks
from plan_records import sha

spec = importlib.util.spec_from_file_location('polish4_b2_next', f.SUP/'plan-next.py')
PN = importlib.util.module_from_spec(spec); spec.loader.exec_module(PN)


class Waiver(override.OwnerOverride):
    def test_G029_later_refusal_or_condition_retires_waiver(self):
        for subject, answer in [('PLAN-START-WITHOUT-RECEIPT', 'لا'),
                                ('PLAN-START-WITHOUT-RECEIPT', 'نعم بعد الإيصال'),
                                ('PLAN-APPROVAL v53', 'لا')]:
            ledger = self.ledger + f'- 2026-11-12T00:00:00Z OWNER chat {subject} Question: «نسحب القرار؟» Answer verbatim: «{answer}»\n'
            (self.tasks/'claude-ledger.md').write_text(ledger)
            self.chain.write_text(override.CHAIN.encode(override.CHAIN.inventory(ledger, self.plan)))
            self.assertTrue(self.waiver(), (subject, answer))

    def test_G029_unrelated_later_decision_keeps_waiver(self):
        ledger = self.ledger + '- 2026-11-12T00:00:00Z OWNER chat OTHER Question: «متابعة؟» Answer verbatim: «لا»\n'
        (self.tasks/'claude-ledger.md').write_text(ledger)
        self.chain.write_text(override.CHAIN.encode(override.CHAIN.inventory(ledger, self.plan)))
        self.assertEqual(self.waiver(), [])


class Policies(unittest.TestCase):
    def setUp(self):
        self.fx=f.Core(); self.fx.setUp(); self.p=self.fx.p
        self.author={'agent':'supervisor','instance':'author'}
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.p.state=Path(self.tmp.name)

    def engine(self, slices, records=(), **policy):
        return Completion(dict(slices=slices,base='a'*40,execution_policy=policy),list(records),self.p)

    def reviewed(self, s, **fields):
        a=dict(slice_id=s['slice_id'],outcome='PASS',author=self.author,review_url='review-'+s['slice_id'],**fields)
        row=f.rec(s['slice_id'],**self.p.save('evidence-'+s['slice_id'],a))
        self.p.save(a['review_url'],dict(reviewer={'agent':'Claude','instance':'reviewer','model':'test'},
                    outcome='PASS',slice_id=s['slice_id'],sha256=row['evidence_sha256'],acceptance=s['acceptance']))
        return row

    def test_G030_dispatch_job_trigger_and_both_exact_heads(self):
        from urllib.parse import urlsplit,parse_qs
        s=f.slice_('MOBILE-IOS-MIN-15',kind='PR',objective='MOBILE-IOS-MIN-15');pr,_=self.fx.pr_fixture(s);pr['merged_at']=None
        policy=dict(ext_merge_prerequisites={s['slice_id']:'dispatch on PR head'},ext_completion_extras={s['slice_id']:'dispatch on main merge head'})
        flags={};calls=[]
        def api(path):
            calls.append(path);url=urlsplit(path)
            if url.path.endswith('/runs'):
                head=parse_qs(url.query)['head_sha'][0]
                if flags.get('missing') or flags.get('missing_head')==head:return dict(total_count=0,workflow_runs=[])
                run=dict(id=17 if head==pr['head']['sha'] else 18,run_attempt=2,head_sha=head,event='workflow_dispatch',status='completed',conclusion='failure',
                         path='.github/workflows/mobile-release-candidate-ci.yml',actor=dict(login='Khalid9814'),triggering_actor=dict(login='Khalid9814'))
                run.update(flags.get('run',{}));return dict(total_count=1,workflow_runs=[run])
            rid=int(url.path.split('/')[2]);head=pr['head']['sha'] if rid==17 else pr['merge_commit_sha']
            job=dict(name='Mobile RC iOS No-Codesign Build',run_id=rid,head_sha=head,status='completed',conclusion='success')
            job.update(flags.get('job',{}));return dict(total_count=1,jobs=[job])
        self.p.api=api
        for change in [dict(missing=True),dict(run=dict(head_sha='c'*40)),dict(run=dict(event='schedule')),
                       dict(run=dict(triggering_actor=dict(login='unrelated'))),dict(run=dict(status='in_progress')),
                       dict(job=dict(name='other job')),dict(job=dict(head_sha='c'*40)),dict(job=dict(conclusion='failure')),
                       dict(job=dict(status='queued')),dict(run=dict(actor=None)),dict(run=dict(id=True)),dict(job=dict(run_id=88))]:
            flags.clear();flags.update(change)
            e=self.engine([s],**policy)
            self.assertFalse(e.merge_ready(1),change)
            self.assertIn('external task evidence unresolved',e.problems[s['slice_id']])
        flags.clear();self.assertTrue(self.engine([s],**policy).merge_ready(1))
        ext=self.engine([],**policy);ext.plan['ext_sources']={s['slice_id']:'retained queue task'}
        self.assertTrue(ext.merge_ready(1))
        self.assertTrue(any('/attempts/2/jobs' in call for call in calls))
        pr['merged_at']='2026-11-11'
        self.assertTrue(self.engine([s],**policy).done(s['slice_id']))
        self.assertTrue(ext.ext_done(s['slice_id']))
        flags['missing_head']=pr['merge_commit_sha']
        self.assertFalse(self.engine([s],**policy).done(s['slice_id']))

    def test_G030_dispatch_replays_captured_api_inputs_without_live_reads(self):
        from types import SimpleNamespace
        from plan_audit import Replay
        s=f.slice_('MOBILE-IOS-MIN-15',kind='PR',objective='MOBILE-IOS-MIN-15');pr,_=self.fx.pr_fixture(s);pr['merged_at']=None;head=pr['head']['sha']
        run=dict(id=17,run_attempt=1,head_sha=head,event='workflow_dispatch',path='.github/workflows/mobile-release-candidate-ci.yml',
                 status='completed',actor=dict(login='Khalid9814'),triggering_actor=dict(login='Khalid9814'))
        job=dict(name='Mobile RC iOS No-Codesign Build',run_id=17,head_sha=head,status='completed',conclusion='success')
        source='github:actions/workflows/mobile-release-candidate-ci.yml/runs?head_sha='+head+'&event=workflow_dispatch&per_page=100'
        jobs='github:actions/runs/17/attempts/1/jobs?per_page=100'
        captured={source:json.dumps(dict(total_count=1,workflow_runs=[run])).encode(),jobs:json.dumps(dict(total_count=1,jobs=[job])).encode()}
        replay=Replay.__new__(Replay);replay.snapshots=SimpleNamespace(read=captured.__getitem__)
        e=self.engine([s],ext_merge_prerequisites={s['slice_id']:'dispatch'});e.provider=replay
        self.assertTrue(e.external_checks(s,pr))
        captured[jobs]=json.dumps(dict(total_count=2,jobs=[job])).encode()
        self.assertFalse(e.external_checks(s,pr));self.assertIn('incomplete',e.problems[s['slice_id']])
        del captured[jobs]
        self.assertFalse(e.external_checks(s,pr));self.assertIn('unresolved',e.problems[s['slice_id']])

    def test_G030_ruleset_execution_and_owner_prerequisite_bind_same_head(self):
        s=f.slice_('CI-READY-2-P1B3B',kind='PR');pr,_=self.fx.pr_fixture(s)
        execution=f.slice_('OWN-RULESET-PRE-EXECUTED');owner=f.slice_('OWN-GH-CI-READY-2-P1B3B',kind='OWNER')
        policy=dict(ext_merge_prerequisites={s['slice_id']:'same head ruleset execution and owner approval'})
        row=self.fx.command(execution,pr=1,head=pr['head']['sha']);approval=f.rec(owner['slice_id'],kind='OWNER')
        self.assertFalse(self.engine([s,execution,owner],[row],**policy).merge_ready(1))
        self.assertTrue(self.engine([s,execution,owner],[row,approval],**policy).merge_ready(1))
        wrong=self.fx.command(execution,pr=1,head='c'*40)
        self.assertFalse(self.engine([s,execution,owner],[wrong,approval],**policy).merge_ready(1))

    def test_G031_distinct_merge_boundary_and_verified_reset(self):
        s=f.slice_('S',kind='PR'); replan=f.slice_('REPLAN-50',evidence_type='reviewed_record')
        commits=[]
        def git(*args):
            if args[0]=='rev-list':return subprocess.CompletedProcess(args,0,'\n'.join(commits),'')
            return subprocess.CompletedProcess(args,0,'','')
        self.p.git=git
        for count in (49,50,99,100):
            self.p.merged=[dict(number=i+1,merge_commit_sha=f'{i+1:040x}') for i in range(count)]
            commits[:]=[p['merge_commit_sha'] for p in self.p.merged]
            e=self.engine([s,replan],replan='due at 50; overdue at 100')
            problem=e.admission_problem(s,new_admission=True)
            self.assertEqual(bool(problem), count>=100, problem)
            # Already admitted work and historical completion are not new admissions.
            self.assertIsNone(e.admission_problem(s))
        doc=b'reviewed full replan'; document=sha(doc); digest=sha(json.dumps(dict(base_sha=commits[-1],document_sha256=document),sort_keys=True,separators=(',',':')).encode()); self.p.raw['document']=doc
        reviews=[]
        for agent in ('Claude','Codex'):
            reviews.append(self.p.save(agent,dict(reviewer={'agent':agent,'instance':'review-'+agent,'model':'test'},outcome='PASS',slice_id='REPLAN-50',sha256=digest)))
        owner=f.rec('REPLAN-50',kind='OWNER')
        self.p.owner.answers['REPLAN-50']=dict(answer='نعم',question='Approve REPLAN-50?',block='OWNER chat REPLAN-50 sha256='+digest+' Question: approval')
        row=self.reviewed(replan,base_sha=commits[-1],document_url='document',document_sha256=document,reviews=reviews,owner=owner)
        commits.clear()
        self.assertIsNone(self.engine([s,replan],[row],replan='required').admission_problem(s,new_admission=True))
        # Exercise the actual chain-backed positive-action verifier too. The
        # header binds the full-replan manifest, rather than borrowing a grant
        # for the distinct on-demand mini-replan route.
        from plan_owner import Owner, CHAIN
        from sup.tests.test_owner_ledger_chain import OwnerChain
        seed=OwnerChain();seed.setUp()
        block='- 2026-11-12T00:00:00Z OWNER chat REPLAN-50 sha256='+digest+' Question: «Approve REPLAN-50?» Answer verbatim: «نعم»'
        ledger=seed.ledger+block+'\n';chain=CHAIN.encode(CHAIN.inventory(ledger,seed.plan))
        self.p.owner=Owner({},lambda:ledger,lambda:chain,expected_head=CHAIN.decode(chain)[-1][3])
        owner=f.rec('REPLAN-50',kind='OWNER',url='ledger:2026-11-12T00:00:00Z',digest=sha(block.encode()))
        row=self.reviewed(replan,base_sha=self.p.merged[-1]['merge_commit_sha'],document_url='document',document_sha256=document,reviews=reviews,owner=owner)
        self.assertIsNone(self.engine([s,replan],[row],replan='required').admission_problem(s,new_admission=True))
        failed=f.rec('REPLAN-50',outcome='FAIL',attempt=2,supersedes=row['row_id'])
        self.assertIsNone(self.engine([s,replan],[row,failed],replan='required').admission_problem(s,new_admission=True))
        self.p.raw['document']=b'tampered'
        self.assertIn('replan',self.engine([s,replan],[row],replan='required').admission_problem(s,new_admission=True).lower())

    def test_G031_overdue_refuses_actual_chooser_admission(self):
        s=chooser.sl('S',1); replan=chooser.sl('REPLAN-50',0,kind='CHECK')
        self.p.merged=[dict(number=i+1,title='historical (OTHER)',merge_commit_sha=f'{i+1:040x}') for i in range(100)]
        self.p.git=lambda *a:subprocess.CompletedProcess(a,0,'\n'.join(p['merge_commit_sha'] for p in self.p.merged),'')
        plan=dict(slices=[s,replan],base='a'*40,execution_policy=dict(completion_records=True,replan='overdue at 100'))
        env=PN.Env(self.p.state,[],[],lambda _:False,lambda _:0,lambda _:'a'*64,lambda *_:(0,'RESULT: CLEAR'))
        env.completion=Completion(plan,[],self.p)
        packet=self.p.state/'plan-packets/S.md';packet.parent.mkdir()
        packet.write_text('TASK_CODE: S\nOBJECTIVE: '+s['objective']+'\nEXPECTED_FILES: '+json.dumps(s['expected_files'])+'\nMEASURED_BASE: '+'a'*40+'\n')
        write_receipt(self.p.state,packet,'a'*64)
        out=PN.evaluate(plan,[],env)
        self.assertNotEqual(out['result'],'ADMIT')
        self.assertTrue(any('REPLAN-50 overdue' in r['reason'] for r in out['skipped']))

    def test_G031_freeze_audit_exception_requires_real_freeze(self):
        s=f.slice_('FIX',kind='PR',generated_by='LR130-REMEDIATE-1')
        rp=f.slice_('REPLAN-50'); self.p.merged=[dict(number=i+1,merge_commit_sha=f'{i+1:040x}') for i in range(100)]
        self.p.git=lambda *a:subprocess.CompletedProcess(a,0,'\n'.join(p['merge_commit_sha'] for p in self.p.merged),'')
        e=self.engine([s,rp],replan='required')
        self.assertTrue(e.replan_problem(s,set()))
        self.assertIsNone(e.replan_problem(s,{'LR130-REAUDIT-1'}))
        self.assertTrue(e.replan_problem(f.slice_('UNRELATED',kind='PR'),{'LR130-REAUDIT-1'}))

    def test_G032_typed_zero_child_closures_and_required_children(self):
        cases=[('LR076-ANSWERS-CHECK',dict(type='owner_answer_search',result='none_found',question='Accounting policy?',asked_utc='2026-11-10T00:00:00Z')),
               ('WD2-V0',dict(type='repair_census',result='no_gaps')),
               ('LR157-API-3-CHECK',dict(type='keep_or_moves',result='KEEP'))]
        for sid, closure in cases:
            s=f.slice_(sid,evidence_type='reviewed_record',closure='adopted prose')
            row=self.reviewed(s,closure=closure)
            self.assertTrue(self.engine([s],[row]).done(sid),sid)
            child=f.slice_('CHILD',generated_by=sid)
            self.assertFalse(self.engine([s,child],[row]).done(sid))
            closure=copy.deepcopy(closure); closure['type']='unknown'
            self.assertFalse(self.engine([s],[self.reviewed(s,closure=closure)]).done(sid))
        s=f.slice_('WD2-V0',evidence_type='reviewed_record',closure='adopted prose')
        child=f.slice_('CHILD',generated_by='WD2-V0'); cr=self.fx.command(child)
        row=self.reviewed(s,closure=dict(type='repair_census',result='repairs_required'))
        self.assertFalse(self.engine([s,child],[row]).done('WD2-V0'))
        self.assertTrue(self.engine([s,child],[row,cr]).done('WD2-V0'))
        unknown=f.slice_('UNKNOWN',closure='invented closure')
        self.assertFalse(self.engine([unknown],[self.fx.command(unknown)]).done('UNKNOWN'))

    def test_G032_command_zero_gap_still_requires_a_successful_run(self):
        s=f.slice_('WD2-V0',closure='if negative cases were missing, the spawned repair slice is done')
        closure=dict(type='repair_census',result='no_gaps')
        self.assertTrue(self.engine([s],[self.fx.command(s,closure=closure)]).done('WD2-V0'))
        self.assertFalse(self.engine([s],[self.fx.command(s,closure=closure,exit_code=1)]).done('WD2-V0'))

    def test_G033_merged_replacement_is_mechanical_and_exact(self):
        s=f.slice_('B085-1R-REPLACE',kind='PR',depends_on=['NEVER'],mechanical_not_needed='#1714 (B085-1R) merged (GitHub reports MERGED)')
        self.p.prs[1714]=dict(number=1714,title='fix (B085-1R)',head=dict(sha='b'*40,ref='topic'),merged_at='2026-11-11',merge_commit_sha='c'*40)
        self.assertTrue(self.engine([s]).done(s['slice_id']))
        self.p.prs[1714]['number']=1715
        self.assertFalse(self.engine([s]).done(s['slice_id']))
        self.p.prs[1714]['number']=1714
        self.p.prs[1714]['merged_at']=None
        self.assertFalse(self.engine([s]).done(s['slice_id']))
        self.p.prs[1714]['merged_at']='2026-11-11'; self.p.reverts.add(1714)
        self.assertFalse(self.engine([s]).done(s['slice_id']))

    def test_G033_no_github_proof_requires_terminal_exact_identity(self):
        s=f.slice_('OWN-GH-TASK',kind='OWNER',mechanical_not_needed='the gated slice merged with no .github path in its merged diff (recorded diff output)')
        pr=dict(number=7,title='fix (TASK)',head=dict(sha='b'*40,ref='topic'),merged_at='2026-11-11',merge_commit_sha='c'*40)
        self.p.prs[7]=pr; self.p.paths=['a.txt']
        row=f.rec(s['slice_id'],kind='OWNER',outcome='NOT_NEEDED',**self.p.save('nn',dict(slice_id=s['slice_id'],outcome='NOT_NEEDED',type='no_github_diff',pr=7,head='b'*40,paths=['a.txt'])))
        self.assertTrue(self.engine([s],[row]).done(s['slice_id']))
        for change in [dict(title='fix (OTHER)'),dict(merged_at=None,state='open')]:
            self.p.prs[7]=dict(pr,**change)
            self.assertFalse(self.engine([s],[row]).done(s['slice_id']))
        self.p.prs[7]=pr; self.p.paths=['.github/workflows/x.yml']
        self.assertFalse(self.engine([s],[row]).done(s['slice_id']))

    def test_G033_unchanged_requires_all_three_successes_and_scope(self):
        check=f.slice_('SANDBOX-RECHECK-S')
        s=f.slice_('OWN-SANDBOX-RETEST-S',kind='OWNER',depends_on=['MISSING'],mechanical_not_needed="SANDBOX-RECHECK-S recorded 'unchanged' (both exit codes 0, empty diff)")
        evidence=dict(result='unchanged',rc_scope=0,rc_closure=0,rc_diff=0,scope=['src/buy.ts'],closure=['src/import.ts'],diff='')
        row=self.fx.command(check,**evidence)
        self.assertTrue(self.engine([s,check],[row]).done(s['slice_id']))
        for change in [dict(rc_scope=1),dict(rc_closure=1),dict(rc_diff=1),dict(scope=[]),dict(closure=[]),dict(diff='src/buy.ts'),dict(result='changed')]:
            self.assertFalse(self.engine([s,check],[self.fx.command(check,**dict(evidence,**change))]).done(s['slice_id']),change)

    def test_G091_historical_go_stays_bound_to_its_merge_after_main_moves(self):
        s=f.slice_('LR106-GO-PACKET',kind='PR')
        pr,_=self.fx.pr_fixture(s)
        live=['d'*40]; seen=[]
        self.p.git=lambda *args:subprocess.CompletedProcess(args,0,live[0],'')
        def binding(release):
            seen.append(release)
            if release not in {'b'*40,'d'*40}:raise ValueError('outside merge voided live audit')
        self.p.audit_binding=binding
        self.assertTrue(self.engine([s]).done(s['slice_id']))
        live[0]='e'*40
        self.assertTrue(self.engine([s]).done(s['slice_id']))
        self.assertEqual(seen,['b'*40,'b'*40])
        pr['merged_at']=None
        self.assertFalse(self.engine([s]).merge_ready(1))
        self.assertIn('e'*40,seen)
        live[0]='d'*40
        self.assertTrue(self.engine([s]).merge_ready(1))


class Chooser(unittest.TestCase):
    def test_G095_json_markdown_shared_corpus_and_duplicate_refusal(self):
        for scope in ['["src/a.py"]', '[\n "src/a.py"\n]', '\n- src/a.py']:
            text='EXPECTED_FILES: '+scope+'\n## Required properties\nProse here\nSAFETY_CHECK: test\n'
            self.assertEqual(PN.parse_expected(text.splitlines()),(['src/a.py'],[]))
        for scope in ['["src/a.py", "src/a.py"]','["../a.py"]','["src/*.py"]','["src/a.py"] junk', '`src/a.py` unexplained prose']:
            self.assertTrue(PN.parse_expected(('EXPECTED_FILES: '+scope).splitlines())[1])
        self.assertTrue(PN.parse_expected(['EXPECTED_FILES: ["a.py"]','## More','EXPECTED_FILES: ["b.py"]'])[1])

    def test_G094_all_blocked_tick_maintains_reminders_and_action(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d); s=chooser.sl('S',1,lock_files=['shared.py']); holder=dict(number=7,title='fix (HOLDER)',files=['shared.py'])
            env=PN.Env(state,[holder],[],lambda _:False,lambda _:0,lambda _:'a'*64,lambda *_:(0,'RESULT: CLEAR')); env.reserve=True
            locks=Locks(state/'locks',100000,[],lambda _: 'BLOCKED',lambda _:False)
            locks.acquire('HOLDER',['shared.py']); bind_locks(locks,'HOLDER',7,state=state)
            locks.now+=90000; locks.open=[holder]; locks.waiters={'shared.py':['S']}; env.locks=locks
            out=PN.evaluate(dict(slices=[s]),[],env)
            self.assertNotEqual(out['result'],'ADMIT')
            reminders=list((state/'locks').glob('*.reminder'))
            self.assertEqual(len(reminders),1)
            self.assertEqual(json.loads(reminders[0].read_text())['frozen_slices'],['S'])
            PN.publish_action(state,{},out)
            self.assertTrue((state/'plan-next-action.json').is_file())

    def test_G094_busy_maintenance_is_bounded_and_stays_observational(self):
        import fcntl
        import multiprocessing
        import time
        with tempfile.TemporaryDirectory() as d:
            state=Path(d); root=state/'locks';root.mkdir()
            ready=multiprocessing.Event();release=multiprocessing.Event()
            def hold():
                with (root/'.choose.lock').open('a') as fd:
                    fcntl.flock(fd,fcntl.LOCK_EX);ready.set();release.wait(5)
            child=multiprocessing.Process(target=hold);child.start()
            try:
                self.assertTrue(ready.wait(2))
                holder=dict(number=7,title='fix (HOLDER)',files=['shared.py'])
                env=PN.Env(state,[holder],[],lambda _:False,lambda _:0,lambda _:'a'*64,lambda *_:(0,'RESULT: CLEAR'))
                env.reserve=True;env.locks=Locks(root,100000,[holder],lambda _:'OPEN',lambda _:True)
                began=time.monotonic();out=PN.evaluate(dict(slices=[chooser.sl('S',1,lock_files=['shared.py'])]),[],env)
                self.assertLess(time.monotonic()-began,2)
                self.assertTrue(any('maintenance' in row for row in out['lock_recovery']))
                self.assertNotEqual(out['result'],'ADMIT')
            finally:release.set();child.join(2)

    def test_G094_wait_action_survives_truncated_skip_display(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);holder=dict(number=7,title='fix (HOLDER)',files=['shared.py'])
            env=PN.Env(state,[holder],[],lambda _:False,lambda _:0,lambda _:'a'*64,lambda *_:(0,'RESULT: CLEAR'))
            out=PN.evaluate(dict(slices=[chooser.sl('S',1,lock_files=['shared.py'])]),[],env,max_reasons=0)
            PN.publish_action(state,{},out)
            self.assertTrue((state/'plan-next-action.json').is_file())
            self.assertEqual(out['lock_waits'][0]['slice_id'],'S')

    def test_G095_queue_and_plan_share_canonical_scope_corpus(self):
        from sup.tests import test_polish3_b6_queue as queue
        fixture=queue.QueueScope('test_G077_json_then_markdown_and_plain_multiline_fields_allow')
        fixture.setUp();self.addCleanup(fixture.doCleanups)
        corpus=[('EXPECTED_FILES: [\n "src/a.py",\n "src/b.py"\n]\n## Required properties\nDetails',True),
                ('EXPECTED_FILES:\n- `src/a.py`\n- `src/b.py`\n## Required properties\nDetails',True),
                ('EXPECTED_FILES: ["src/a.py"]\n## Details\nEXPECTED_FILES: ["src/b.py"]',False),
                ('EXPECTED_FILES: ["src/a.py"] extra JSON data\n## Details',False),
                ('EXPECTED_FILES: ["src/a.py", "src/a.py"]\n## Details',False)]
        for text,valid in corpus:
            with self.subTest(text=text):
                result=fixture.gate(text);paths,bad=PN.parse_expected(text.splitlines())
                self.assertEqual(result.returncode==0,valid,result.stdout+result.stderr)
                self.assertEqual(bool(paths) and not bad,valid)
                if valid:self.assertEqual(paths,['src/a.py','src/b.py'])
