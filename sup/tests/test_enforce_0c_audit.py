"""Cases h and i: admission/scope, citations, snapshot-code replay and full DAG."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_audit import verify_artifact,binding,mechanical,CODE,Snapshots
from plan_audit_orders import audit_loop,after_loop,census_orders
from plan_records import sha,COLUMNS
from queue_registry import encode as registry_bytes
from plan_completion import Completion
from sup.tests.test_enforce_0c import Provider,slice_,rec
from sup.tests.test_plan_enforcement import git_repo,commit,sh
SUP=Path(__file__).resolve().parents[1]


class CaseI(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name)
        self.scope=['scope '+str(n) for n in range(11)]+['MECHANICAL: done']
        self.a=dict(command='audit-run',run_id='run1',slice_id='LR130-AUDIT',auditor={'agent':'Claude','model':'opus','instance':'auditor'},
                    audited_sha='a'*40,scope=self.scope,outcome='CLEAN',transcript_sha256=sha(b'transcript'),
                    pilot_commit='b'*40,context={'state':'/virtual/state','repo':'/virtual/repo'},inputs=[],code=[],consumed_inputs=[],
                    entries=[dict(scope=s,outcome='PASS',method='read and reran',citations=[dict(kind='file',path='a',sha256='b'*64)]) for s in self.scope[:-1]])
        (self.root/'transcript.log').write_bytes(b'transcript');(self.root/'code').mkdir()
        for name in CODE:
            (self.root/'code'/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(SUP/name,self.root/'code'/name)
            self.a['code'].append(dict(file=name,sha256=sha((SUP/name).read_bytes())))
        self.make_snapshots()
        output=mechanical(self.root,self.a).decode();self.a['mechanical']=dict(output=output,sha256=sha(output.encode()))
        self.receipt();self.write_artifact()
    def tearDown(self):self.t.cleanup()
    def receipt(self):
        self.r=dict(slice_id=self.a['slice_id'],sha256=sha(json.dumps(self.a,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()),
                    outcome='PASS',head=self.a['audited_sha'],scope=self.scope,transcript_sha256=self.a['transcript_sha256'],mechanical_sha256=self.a['mechanical']['sha256'],
                    reviewer={'agent':'Codex','model':'sol','instance':'reviewer'},rechecks=copy.deepcopy(self.a['entries']))
    def write_artifact(self):
        (self.root/'artifact.json').write_text(json.dumps(self.a,sort_keys=True,separators=(',',':'),ensure_ascii=False))
    def make_snapshots(self):
        s=slice_('S');plan=dict(base='a'*40,generated='2026-11-11',slices=[s,slice_('LR130-AUDIT',order=2)])
        finding=dict(slice_id='S',outcome='PASS',command='check S',run_id='cmd1',exit_code=0,output='PASS')
        finding['output_sha256']=sha(b'PASS');raw=json.dumps(finding).encode();url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1'
        row=rec('S',url=url,digest=sha(raw));text='\t'.join(COLUMNS)+'\n'+'\t'.join(row[k] for k in COLUMNS)+'\n'
        inputs={'plan':json.dumps(plan).encode(),'split-inventory':b'[]','scope-inventory':b'[]','exclusions-valid':b'1','merged':b'[]','open':b'[]','completions':text.encode(),
                '/virtual/state/approved-queue-tasks.tsv':registry_bytes([]),
                '/virtual/state/no-light-gate-codes':b'', '/virtual/state/heavy-gate-pass.tsv':b'',
                'git:'+json.dumps(('rev-parse','origin/main')):json.dumps(dict(returncode=0,stdout='a'*40+'\n',stderr='')).encode(),
                'github:issues/comments/1':json.dumps(dict(id=1,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
                    created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'),body=raw.decode())).encode()}
        for n,(source,data) in enumerate(inputs.items()):
            name='input-'+str(n);(self.root/name).write_bytes(data)
            self.a['inputs'].append(dict(source=source,file=name,sha256=sha(data)))
        self.a['consumed_inputs']=list(inputs)
    def verify(self,a=None,r=None,resolve=lambda c,h:True,recompute=mechanical):
        return verify_artifact(a or self.a,r or self.r,self.root,self.scope,resolve,code_check=lambda root,a:True,recompute=recompute,trusted_plan_sha256=next(x['sha256'] for x in self.a['inputs'] if x['source']=='plan'))
    def test_i_positive_real_snapshot_completion_and_snapshot_code_subprocess(self):
        self.assertTrue(self.verify())
        self.assertTrue(self.verify(recompute=None))  # actual subprocess runs ONLY saved completion code
    def test_i_valid_release_binding_with_real_git_and_real_snapshot_subprocess(self):
        repo=git_repo(self.root/'release-repo');base=sh(repo,'git','rev-parse','HEAD');self.a['audited_sha']=base
        item=next(r for r in self.a['inputs'] if r['source'].startswith('git:'))
        raw=json.dumps(dict(returncode=0,stdout=base+'\n',stderr='')).encode();(self.root/item['file']).write_bytes(raw);item['sha256']=sha(raw)
        self.receipt();self.write_artifact();ar=(self.root/'artifact.json').read_bytes();rr=json.dumps(self.r).encode()
        report=dict(audited_sha=base,outcome='CLEAN',artifact={'url':'artifact','sha256':sha(ar)},receipt={'url':'receipt','sha256':sha(rr)})
        directory=repo/'docs/release-evidence/run1/tools';directory.mkdir(parents=True)
        for code in self.a['code']:
            (directory/code['file']).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(self.root/'code'/code['file'],directory/code['file'])
        (repo/'docs/release').mkdir();(repo/'docs/release/FINAL_AUDIT_LR130.md').write_text('AUDIT_BINDING: '+json.dumps(report)+'\n')
        sh(repo,'git','add','docs');sh(repo,'git','commit','-qm','audit evidence');release=sh(repo,'git','rev-parse','HEAD')
        class P:
            def git(self,*args):return subprocess.run(['git','-C',str(repo),*args],capture_output=True,text=True)
            def read(self,url):return ar if url=='artifact' else rr
            def resolve_citation(self,*a):return True
        self.assertTrue(binding(P(),release,report,self.a,self.r,self.root,self.scope,code_check=lambda root,a:True,
                              trusted_plan_sha256=next(r['sha256'] for r in self.a['inputs'] if r['source']=='plan')))
    def test_i_artifact_command_sha_scope_outcome_provenance_negatives(self):
        mutations=[lambda a:a.update(command='other'),lambda a:a.update(run_id=''),lambda a:a.update(audited_sha='a'*12),
                   lambda a:a.update(outcome='FAIL'),lambda a:a['scope'].pop(),lambda a:a['entries'].pop(),
                   lambda a:a['entries'][0].update(citations=[]),lambda a:a['entries'][0].update(method='')]
        for mutate in mutations:
            a=copy.deepcopy(self.a);mutate(a)
            with self.assertRaises((ValueError,KeyError)):self.verify(a=a)
        with self.assertRaises(ValueError):self.verify(resolve=lambda c,h:False)
    def test_i_receipt_author_same_model_missing_recheck_and_unrelated_binding(self):
        mutations=[lambda r:r['reviewer'].update(instance='auditor'),lambda r:r['reviewer'].update(model='opus'),
                   lambda r:r['rechecks'].pop(),lambda r:r.update(rechecks=[]),lambda r:r.update(sha256='f'*64),
                   lambda r:r.update(head='f'*40),lambda r:r.update(mechanical_sha256='f'*64)]
        for mutate in mutations:
            r=copy.deepcopy(self.r);mutate(r)
            with self.assertRaises(ValueError):self.verify(r=r)
    def test_i_snapshot_and_transcript_changes_missing_inputs_mechanical_output(self):
        p=self.root/self.a['inputs'][0]['file'];raw=p.read_bytes();p.write_bytes(raw+b' ')
        with self.assertRaises(ValueError):self.verify()
        p.write_bytes(raw)
        a=copy.deepcopy(self.a);a['inputs'].pop()
        with self.assertRaises(ValueError):mechanical(self.root,a)
        a=copy.deepcopy(self.a);a['mechanical']['output']='{}'
        with self.assertRaises(ValueError):self.verify(a=a)
        (self.root/'transcript.log').write_bytes(b'changed')
        with self.assertRaises(ValueError):self.verify()
    def test_i_code_changed_or_missing_and_never_trust_an_attested_mechanical(self):
        from plan_audit import code_valid
        (self.root/'code'/CODE[0]).write_text('changed')
        self.assertFalse(code_valid(self.root,self.a))
        with self.assertRaises(ValueError):verify_artifact(self.a,self.r,self.root,self.scope,lambda c,h:True)
        self.assertEqual(json.loads(self.a['mechanical']['output']),{'S':True})
    def test_i_substituted_plan_cannot_authorize_a_clean_artifact(self):
        with self.assertRaisesRegex(ValueError,'owner-approved'):
            verify_artifact(self.a,self.r,self.root,self.scope,lambda c,h:True,code_check=lambda root,a:True,recompute=mechanical)
    def test_i_scope_order_boundary_and_two_generated_rounds(self):
        plan=dict(slices=[slice_('S',order=1),slice_('LR130-AUDIT',order=2),slice_('LR130-REMEDIATE',order=3),slice_('LR130-REAUDIT',order=4),slice_('LR130-EVIDENCE',order=5),slice_('LR106-GO-PACKET',order=6),slice_('OWN-AFTER-GO',order=7)])
        two=audit_loop(plan,2,[slice_('FIX-2-1')]);plan=after_loop(plan,two)
        three=audit_loop(plan,3,[slice_('FIX-3-1')]);plan=after_loop(plan,three)
        e=Completion(plan,[],Provider())
        self.assertIn('FIX-2-1',e.audit_scope('LR130-REAUDIT-2'));self.assertNotIn('FIX-3-1',e.audit_scope('LR130-REAUDIT-2'))
        scope=e.audit_scope('LR130-REAUDIT-3');self.assertIn('FIX-2-1',scope);self.assertIn('FIX-3-1',scope)
        self.assertFalse(any(x.startswith(('LR130-AUDIT','LR130-REMEDIATE','LR130-REAUDIT')) for x in scope))
        self.assertNotIn('LR106-GO-PACKET',scope);self.assertNotIn('OWN-AFTER-GO',scope)
        self.assertEqual(audit_loop(plan,4,[])[0]['slice_id'],'OWN-LR130-LOOP-ESCALATION')
        fractional=census_orders(1,[slice_('C1')]);self.assertEqual(fractional[0]['order'],1.001)
        p=Provider();e=Completion(dict(slices=[*fractional,slice_('LR130-AUDIT',order=2)]),[],p)
        self.assertIn('C1',e.audit_scope('LR130-AUDIT'));self.assertIn('audit scope not complete',e.admission_problem(e.slices['LR130-AUDIT']))


class CaseIBinding(unittest.TestCase):
    def test_i_full_dag_side_branch_change_then_revert_never_binds(self):
        with tempfile.TemporaryDirectory() as d:
            repo=git_repo(Path(d)/'repo');base=sh(repo,'git','rev-parse','HEAD')
            sh(repo,'git','checkout','-qb','side');commit(repo,'other.txt','changed\n')
            sh(repo,'git','rm','other.txt');sh(repo,'git','commit','-qm','revert side change')
            sh(repo,'git','checkout','-q','main');sh(repo,'git','merge','--no-ff','-qm','merge side','side')
            release=sh(repo,'git','rev-parse','HEAD')
            class P:
                def git(self,*a):return subprocess.run(['git','-C',str(repo),*a],capture_output=True,text=True)
                def read(self,u):return json.dumps({'a':1} if u=='a' else {'r':1}).encode()
                def resolve_citation(self,*a):return True
            p=P();a={'a':1,'audited_sha':base,'run_id':'run'};r={'r':1}
            # Skip artifact validation only to isolate the real full-DAG path boundary.
            report=dict(audited_sha=base,outcome='CLEAN',artifact={'url':'a','sha256':sha(p.read('a'))},receipt={'url':'r','sha256':sha(p.read('r'))})
            a_raw=json.dumps(a).encode();r_raw=json.dumps(r).encode();p.read=lambda u:a_raw if u=='a' else r_raw
            report['artifact']['sha256']=sha(a_raw);report['receipt']['sha256']=sha(r_raw)
            from unittest.mock import patch
            with patch('plan_audit.verify_artifact',return_value=True):
                with self.assertRaisesRegex(ValueError,'intervening commit'):binding(p,release,report,a,r,d,[])
                a['audited_sha']='f'*40;report['audited_sha']='f'*40
                with self.assertRaisesRegex(ValueError,'ancestor'):binding(p,release,report,a,r,d,[])


class CaseH(unittest.TestCase):
    def test_h_generated_digest_two_reviews_owner_digest_and_pure_split(self):
        p=Provider();gen=slice_('CENSUS');child=slice_('CHILD',kind='PR',order=1.001,generated_by='CENSUS')
        bundle=[child];digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
        p.owner.answers['CENSUS']=dict(**{'class':'a'},answer='نعم',question='CENSUS '+digest)
        reviews=[]
        for agent in ['Claude','Codex']:
            review=dict(slice_id='CENSUS',sha256=digest,outcome='PASS',reviewer={'agent':agent,'model':agent,'instance':agent+' reader'})
            ev=p.save(agent,review);reviews.append(dict(evidence_url=ev['evidence_url'],evidence_sha256=ev['evidence_sha256']))
        a=dict(slices=bundle,digest=digest,owner={},reviews=reviews,author={'agent':'supervisor','instance':'supervisor'})
        r=rec('CENSUS',kind='MINI-REPLAN-APPROVED',**p.save('mini',a));e=Completion({'slices':[gen,child]},[r],p)
        self.assertTrue(e.generated(child));edited=dict(child,expected_files=['extra']);self.assertFalse(e.generated(edited))
        a['reviews'].pop();r=rec('CENSUS',kind='MINI-REPLAN-APPROVED',**p.save('mini',a));self.assertFalse(Completion({'slices':[gen,child]},[r],p).generated(child))
        self.assertFalse(Completion({'slices':[gen,child]},[],p).generated(child))
        # A bare callback cannot establish a current parent/receipt lineage.
        p.pure_split=lambda s:True;self.assertFalse(Completion({'slices':[gen,child]},[],p).generated(child))
        p.owner.answers['CENSUS']['question']='no digest';self.assertFalse(e.generated(child))


class OverlayTests(unittest.TestCase):
    def test_h_approved_overlay_applies_in_memory_and_edit_fails(self):
        from plan_overlays import apply
        p=Provider();gen=slice_('CENSUS');child=slice_('CHILD',kind='PR',order=1.001,generated_by='CENSUS')
        base={'slices':[gen]};original=copy.deepcopy(base);bundle=[child]
        digest=sha(json.dumps(bundle,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
        p.owner.answers['CENSUS']=dict(**{'class':'a'},answer='نعم',question='CENSUS '+digest)
        reviews=[]
        for agent in ['Claude','Codex']:
            value=dict(slice_id='CENSUS',sha256=digest,outcome='PASS',reviewer={'agent':agent,'model':agent,'instance':agent+' reader'})
            reviews.append(p.save(agent,value))
        value=dict(slices=bundle,digest=digest,owner={},reviews=reviews,author={'agent':'supervisor','instance':'supervisor'})
        row=rec('CENSUS',kind='MINI-REPLAN-APPROVED',**p.save('proposal',value))
        effective=apply(base,[row],p);self.assertEqual(base,original);self.assertEqual(len(effective['slices']),2)
        child['expected_files']=['unexpected'];p.save('proposal',value)
        with self.assertRaises(ValueError):apply(base,[row],p)
    def test_h_actual_pure_split_receipt_equal_union_and_objective(self):
        from plan_evidence import Provider as LiveProvider
        from plan_overlays import apply
        with tempfile.TemporaryDirectory() as d:
            parent=slice_('P',kind='PR',expected_files=['a','b']);children=[slice_('A',kind='PR',order=1.001,objective=parent['objective'],expected_files=['a']),slice_('B',kind='PR',order=1.002,objective=parent['objective'],expected_files=['b'])]
            # F171: every split child retains the parent acceptance/check constraints.
            for child in children:
                for key in ('acceptance','check_command'):
                    if key in parent:child[key]=copy.deepcopy(parent[key])
            p=object.__new__(LiveProvider);p.plan={'slices':[parent]};p.state=Path(d);p.inputs={};p.merged=[];p.open_prs=[]
            receipt=dict(kind='PURE_SPLIT',author={'role':'supervisor'},parent='P',objective=parent['objective'],children=children,assents=[dict(agent=x,assent='AGREE') for x in ['Claude','Codex']])
            raw=json.dumps(receipt).encode();p.read=lambda url:raw
            proposal=dict(parent='P',objective=parent['objective'],children=children,supervisor_receipt={'url':'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1','sha256':sha(raw)})
            (p.state/'plan-splits').mkdir()
            for c in children:(p.state/'plan-splits'/f'{c["slice_id"]}.json').write_text(json.dumps(proposal))
            self.assertTrue(p.pure_split(children[0]));effective=apply(p.plan,[],p)
            self.assertEqual(len(effective['slices']),3);self.assertEqual(effective['slices'][0]['split_children'],['A','B'])
            proposal['children'][0]['expected_files']=['extra']
            (p.state/'plan-splits/A.json').write_text(json.dumps(proposal));self.assertFalse(p.pure_split(children[0]))


if __name__=='__main__':unittest.main()
