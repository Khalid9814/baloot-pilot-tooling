"""Cases d/e/f/l/p/q/r: behavior and adversarial/concurrency probes."""
import hashlib
import importlib.util
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_locks import Locks, Refused, resolved_problems
from sup.tests.plan_lock_fixture import bind as bind_locks
from plan_freeze import problem
from merge_enforcement import owner_merge, github_approval, published_evidence
SUP = Path(__file__).resolve().parents[1]


def contend(root, sid, names, barrier, results):
    locks = Locks(root, 100000, [], lambda n:'OPEN', lambda s:False)
    barrier.wait()
    try:
        locks.acquire(sid,names); results.put((sid,True))
    except (Refused,OSError):
        results.put((sid,False))


class CaseF(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.root=Path(self.t.name)
        self.status='OPEN'; self.live=False; self.prs=[]
        self.locks=Locks(self.root,100000,self.prs,lambda n:self.status,lambda s:self.live)
    def tearDown(self): self.t.cleanup()
    def test_f_open_closed_merged_long_repair_and_unreadable(self):
        for status, released in [('OPEN',False),('CLOSED',False),('MERGED',False),('UNKNOWN',False)]:
            with self.subTest(status=status):
                for p in self.root.glob('*.json'): p.unlink()
                self.status='OPEN'; self.locks.acquire('A',['module']); bind_locks(self.locks,'A',22)
                self.locks.now+=90000; self.status=status
                if status=='UNKNOWN':
                    with self.assertRaises(Refused): self.locks.recover()
                else: self.assertEqual(not self.locks.recover(),released)
                self.assertEqual(self.locks.path('module').exists(),not released)
                if status in ('CLOSED', 'MERGED'):
                    self.assertTrue(any(row['kind'] == 'lock-terminal-close-required' and row['terminal'] == status
                                        for row in self.locks.diagnostics))
                    self.assertFalse((self.root / '.pending').exists())
    def test_f_stale_claim_needs_no_live_slot_and_no_open_writer(self):
        self.locks.acquire('A',['module']); self.locks.now+=21601
        self.live=True; self.assertTrue(self.locks.recover())
        self.live=False; self.prs.append(dict(number=8,title='unrelated',files=['module']))
        self.assertTrue(self.locks.recover())
        self.prs.clear(); self.assertFalse(self.locks.recover()); self.assertTrue(self.locks.log)
    def test_f_incomplete_or_malformed_keeps_locks(self):
        self.locks.acquire('A',['module'])
        self.prs.append(dict(files=[],truncated=True))
        with self.assertRaises(Refused): self.locks.recover()
        self.prs.clear(); self.locks.path('module').write_text('{')
        with self.assertRaises(ValueError): self.locks.acquire('B',['module'])
        self.assertTrue(self.locks.path('module').exists())
    def test_f_concurrent_single_shared_and_partial_overlap(self):
        for left,right in [(['module'],['module']),(['A','B'],['B','C'])]:
            with tempfile.TemporaryDirectory() as d:
                ctx=multiprocessing.get_context('fork'); b=ctx.Barrier(2); q=ctx.Queue()
                ps=[ctx.Process(target=contend,args=(d,sid,names,b,q)) for sid,names in [('LR007',left),('LR025',right)]]
                for p in ps: p.start()
                for p in ps: p.join(15); self.assertEqual(p.exitcode,0)
                result=[q.get(timeout=2),q.get(timeout=2)]
                self.assertEqual(sum(ok for _,ok in result),1)
                winner=next(s for s,ok in result if ok)
                self.assertTrue(all(json.loads(p.read_text())['slice_id']==winner for p in Path(d).glob('*.json')))
    def test_f_third_create_failure_rolls_back_every_record(self):
        # G144 (audit9/b7-ledger): refused admission rolls back its whole set;
        # restart cannot turn a failed reservation into admitted work.
        real=self.locks._save
        def fail(path,row):
            if path==self.locks.path('C'):raise PermissionError('third publication')
            return real(path,row)
        with patch.object(self.locks,'_save',side_effect=fail):
            with self.assertRaises(PermissionError):self.locks.acquire('S',['A','B','C'])
        self.assertFalse((self.root/'.pending').exists())
        self.assertEqual(self.locks.records(),[])
        self.assertTrue(self.locks.acquire('NEXT',['A','B','C']))
        self.assertFalse((self.root/'.pending').exists())
    def test_f_resolved_locks_and_near_600_for_every_packet(self):
        plan={'slices':[{'lock_files':['app.module.ts']}]}; s={'lock_files':[]}
        self.assertTrue(resolved_problems(plan,s,['app.module.ts']))
        s['lock_files']=['app.module.ts']; self.assertEqual(resolved_problems(plan,s,['app.module.ts']),[])
        self.assertTrue(resolved_problems(plan,s,['new.ts'],lambda p:590))
        self.assertFalse(resolved_problems(plan,s,['new.ts'],lambda p:590,{'new.ts':0}))
    def test_f_blocked_keeps_until_published_superseding_decision(self):
        self.locks.acquire('A',['module']); bind_locks(self.locks,'A',22)
        self.status='BLOCKED'; self.locks.now+=90001
        self.assertTrue(self.locks.recover()); self.assertTrue(self.locks.blocked)
        self.locks.decision=lambda r:True
        self.assertFalse(self.locks.recover()); self.assertTrue(self.locks.log)
    def test_f_unreadable_liveness_never_releases(self):
        from plan_locks import slot_live
        claim=(Path('slot1'),'slot 1: A title',0)
        with patch('subprocess.run') as call:
            call.return_value.returncode=1;call.return_value.stdout=''
            with self.assertRaises(Refused):slot_live(self.root,'A',[claim])
            call.return_value.returncode=0;call.return_value.stdout='active\n'
            self.assertTrue(slot_live(self.root,'A',[claim]))
            call.return_value.stdout='inactive\n';self.assertFalse(slot_live(self.root,'A',[claim]))


class CaseL(unittest.TestCase):
    def test_l_freeze_queue_export_fixes_and_round3(self):
        plan={'slices':[dict(slice_id='FIX-2-1',generated_by='LR130-REMEDIATE-2')]}
        started={'LR130-REAUDIT'}; done=lambda s:False
        for sid in ['UNRELATED','EXT:QUEUE','COMPLETIONS-EXPORT-50']:
            self.assertTrue(problem(plan,sid,started,done))
        for sid in ['LR130-EVIDENCE','LR130-REMEDIATE-2','LR130-REAUDIT-2','FIX-2-1','LR106-GO-PACKET']:
            self.assertIsNone(problem(plan,sid,started,done))
        self.assertIsNone(problem(plan,'OTHER',started,done,exact_exception=True))
        self.assertTrue(problem(plan,'LR130-EVIDENCE',started,done,round3_failed=True))
        self.assertIsNone(problem(plan,'OWN-LR130-LOOP-ESCALATION',started,done,round3_failed=True))
        self.assertIsNone(problem(plan,'OTHER',started,lambda s:True))


class CasePQR(unittest.TestCase):
    def test_p_owner_merge_paths_always_held(self):
        for p in ['AGENTS.md','CLAUDE.md','docs/agents/a.md','.codex/a','docs/rules/x','production/secrets/x']:
            self.assertTrue(owner_merge([p]))
        self.assertFalse(owner_merge(['src/a.ts']))
    def test_q_rebased_old_and_wrong_head_records_refused(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'owner-approved-github-5'; h='a'*40; diff='b'*64
            for body in [f'{diff} ledger:2026-11-11T00:00:00Z {h} REBASED_FROM={h}', f'{diff} ledger:x '+ 'c'*40]:
                p.write_text(body); self.assertFalse(github_approval(d,5,h,diff))
            p.write_text(f'{diff} ledger:2026-11-11T00:00:00Z {h}')
            with patch('merge_enforcement.subprocess.run') as call:
                call.return_value.returncode=0
                self.assertTrue(github_approval(d,5,h,diff))
    def test_r_existing_single_parser_regression(self):
        r=subprocess.run(['bash',str(SUP/'tests/test-ledger-approval-check.sh')],capture_output=True,text=True)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)


class CaseDE(unittest.TestCase):
    def test_d_e_single_slot_and_real_git_regate(self):
        # Existing tests create real diverging branches and mutate main paths.
        from sup.tests.test_plan_enforcement import CaseD_MergeSlot, CaseE_AnyDiffRegate
        suite=unittest.TestSuite([unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in [CaseD_MergeSlot,CaseE_AnyDiffRegate]])
        result=unittest.TestResult(); suite.run(result)
        self.assertTrue(result.wasSuccessful(),result.errors+result.failures)
    def test_e_agreement_assessment_both_published_decisions_required(self):
        h='a'*40
        r=dict(head=h,agreement='https://github.com/x/agreement',author_assessment={'complete':True},
               decisions=[dict(model=m,head=h,verdict='PASS',published_url='https://github.com/x/decision') for m in ['Claude','Codex']])
        def check(row):
            import copy
            row=copy.deepcopy(row);data={}
            for i,d in enumerate(row['decisions']):
                url='https://github.com/x/decision'+str(i);data[url]=json.dumps(d).encode()
                row['decisions'][i]=dict(model=d['model'],published_url=url,published_sha256=hashlib.sha256(data[url]).hexdigest())
            url='https://github.com/x/review';data[url]=json.dumps(dict(head=h)).encode()
            row['independent_review']=dict(published_url=url,published_sha256=hashlib.sha256(data[url]).hexdigest())
            raw=json.dumps(row).encode();data['https://github.com/x/record']=raw
            body='MERGE_RECORD: https://github.com/x/record '+hashlib.sha256(raw).hexdigest()
            return published_evidence(body,h,lambda u:data[u])
        self.assertTrue(check(r))
        for key,value in [('agreement',''),('author_assessment',{}),('decisions',r['decisions'][:1]),('head','b'*40)]:
            self.assertFalse(check(dict(r,**{key:value})))
        self.assertFalse(published_evidence('',h,lambda u:b''))


class CaseDOutside(unittest.TestCase):
    def test_d_l_outside_merge_detected_and_binding_void(self):
        from plan_observe import observe
        with tempfile.TemporaryDirectory() as d:
            plan={'base':'a'*40,'slices':[]}; merged=[dict(number=8,merge_commit_sha='b'*40)]
            out=observe(plan,d,'b'*40,merged,{'LR130-REAUDIT'},lambda s:False,
                        lambda a,b:['b'*40],lambda n:'QUEUE')
            self.assertTrue(out); self.assertTrue((Path(d)/'audit-binding-invalid').is_file())
            self.assertEqual(observe(plan,d,'b'*40,merged,{'LR130-REAUDIT'},lambda s:False,
                        lambda a,b:[],lambda n:'QUEUE'),[])
            (Path(d)/'plan-observed-main').write_text('a'*40)
            self.assertEqual(observe(plan,d,'b'*40,merged,{'LR130-REAUDIT'},lambda s:False,
                        lambda a,b:['b'*40],lambda n:'LR130-EVIDENCE'),[])


class ParserAmbiguity(unittest.TestCase):
    def test_r_all_affirmatives_and_duplicate_fields_questions_refused(self):
        import os
        h='a'*40;diff='b'*64;ts='2026-11-11T00:00:00Z'
        header=f'- {ts} OWNER chat GITHUB-APPROVAL pr=#1800 head={h} diff={diff}'
        q='Question: «توافق #1800 head='+h[:12]+' diff='+diff[:12]+'؟»'
        with tempfile.TemporaryDirectory() as d:
            ledger=Path(d)/'ledger'
            def check(line):
                from sup.tests.owner_fixture import write
                evidence=write(d,line)
                return subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),'1800',h,diff,ts],env=dict(os.environ,**evidence),capture_output=True).returncode
            for answer in ['نعم','موافق','أوافق','نعم موافق','نعم اعتمده','نعم أوافق','نعم ادمج','ادمج']:
                self.assertEqual(check(header+' '+q+' Answer verbatim: «'+answer+'»'),0)
            for line in [header+' pr=#1801 '+q+' Answer verbatim: «نعم»',
                         header+' '+q+' Answer verbatim: «لا» '+q+' Answer verbatim: «نعم»',
                         header+' '+q+' Answer verbatim: «إذا كان آمن»',header+' '+q+' Answer verbatim: «نعم؟»']:
                self.assertNotEqual(check(line),0)


if __name__=='__main__': unittest.main()
