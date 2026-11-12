"""Cases g/h/j/k/m/n/o/t/v/y: strict v53 evidence behavior, offline."""
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_records import read_records,sha,COLUMNS
from plan_completion import Completion
from plan_owner import Owner,other_branch
from plan_pr import identifies,complete
from plan_heavy import gate_rows,merge_only,gate_pass,light_basis
from plan_receipt import verify as verify_receipt, PARTS, APPROVED
from sup.tests.test_plan_enforcement import git_repo,commit,sh
SUP=Path(__file__).resolve().parents[1]


def rec(sid,kind='CHECK',outcome='PASS',url='finding',digest='a'*64,attempt=1,supersedes='-',row_id=None,**kw):
    return dict(row_id=row_id or sid+str(attempt),sid=sid,slice_id=sid,kind=kind,attempt=str(attempt),supersedes=supersedes,
                utc_date='2026-11-11T00:00:00Z',outcome=outcome,evidence_url=kw.get('evidence_url',url),evidence_sha256=kw.get('evidence_sha256',digest),who='author',invalid=None)


def slice_(sid,kind='CHECK',order=1,**kw):
    return dict(dict(slice_id=sid,kind=kind,order=order,objective='objective '+sid,acceptance='accept '+sid,
                     evidence_type='command',check_command='check '+sid,depends_on=[],expected_files=['a.txt']),**kw)


class FakeOwner:
    def __init__(self):self.answers={};self.lines=[];self.exact_ok=True
    def answer(self,sid,r,point=None):
        if sid not in self.answers:raise ValueError('no owner answer')
        return self.answers[sid]
    def approved(self,sid,r):
        a=self.answer(sid,r)
        if a['answer']!='نعم':raise ValueError('no approval')
        return a
    def exact(self,*a):return self.exact_ok
    def blocks(self):return [('1-1',x) for x in self.lines]
    def block(self,reference):return self.lines[0]


class Provider:
    def __init__(self):
        self.raw={};self.owner=FakeOwner();self.merged=[];self.open_prs=[];self.prs={};self.gate_rows=[]
        self.no_light_codes=[];self.green=True;self.current=True;self.reverts=set();self.paths=['a.txt'];self.rows={}
    def read(self,u):return self.raw[u]
    def save(self,u,a):self.raw[u]=json.dumps(a).encode();return dict(evidence_url=u,evidence_sha256=sha(self.raw[u]))
    def pr(self,n):return self.prs[n]
    def ci_green(self,h):return self.green
    def up_to_date(self,h):return self.current
    def independent_head(self,p):return True
    def on_main(self,h):return True
    def first_parent(self,h):return True
    def before_base(self,h):return False
    def reverted(self,n):return n in self.reverts
    def changed_files(self,n):return self.paths
    def packet_paths(self,c):return ['a.txt']
    def allowed_answers(self,sid):return {'staging','production','no reset'}
    def owner_gate(self,sid,r,intended_pr=None):return self.owner.exact_ok
    def owner_merge_gate(self,sid,r):return self.owner.exact_ok
    def pure_split(self,s):return False
    def github_diff(self,p):return 'b'*64
    def verify_agreement(self,*a):return True
    def postmerge_attempted(self,n):return False
    def ruleset_proof(self,a):return True
    def git(self,*a):
        if a[0]=='merge-base':return subprocess.CompletedProcess(a,0,'','')
        return subprocess.CompletedProcess(a,1,'','')


class Core(unittest.TestCase):
    def setUp(self):self.p=Provider()
    def engine(self,slices,records=()):return Completion(dict(slices=slices,generated='2026-11-11',ext_sources={}),list(records),self.p)
    def command(self,s,**kw):
        a=dict(slice_id=s['slice_id'],outcome='PASS',command=s['check_command'],run_id='run1',exit_code=0,output='PASS output')
        a.update(kw);a['output_sha256']=sha(a['output'].encode())
        return rec(s['slice_id'],**self.p.save('finding',a))
    def pr_fixture(self,s,**kw):
        h='a'*40;p=dict(number=1,title='fix ('+s['slice_id']+')',body='('+s['slice_id']+')',head={'sha':h,'ref':'topic'},merged_at='2026-11-11',merge_commit_sha='b'*40)
        p.update(kw)
        r=dict(slice_id=s['slice_id'],objective=s['objective'],head=h,agreement='posted agreement',author={'agent':'Codex','model':'sol','instance':'writer'},
               author_assessment={'complete':True},finding_sha256='c'*64,
               independent_review=dict(reviewer={'agent':'Claude','model':'opus','instance':'reviewer'},outcome='PASS',slice_id=s['slice_id'],sha256='c'*64,head=h,objective=s['objective']),
               decisions=[dict(model=m,head=h,verdict='PASS',published_url='https://github.com/x/decision') for m in ['Claude','Codex']])
        self.publish(p,r);self.p.prs[1]=p;self.p.merged=[p]
        self.p.gate_rows=[dict(head=h,branch='topic',mode='heavy')]
        return p,r
    def publish(self,p,r):
        r=copy.deepcopy(r)
        for i,d in enumerate(r.get('decisions',[])):
            url='decision'+str(i);raw=json.dumps(d).encode();self.p.raw[url]=raw
            r['decisions'][i]=dict(model=d['model'],published_url=url,published_sha256=sha(raw))
        review=r.get('independent_review',{});raw=json.dumps(review).encode();self.p.raw['review']=raw
        r['independent_review']=dict(published_url='review',published_sha256=sha(raw))
        raw=json.dumps(r).encode();self.p.raw['record']=raw
        p['body']='('+r['slice_id']+')\nMERGE_RECORD: record '+sha(raw)
    def test_completion_attempt_chain_bad_later_row_invalidates_old_pass(self):
        s=slice_('S');r=self.command(s)
        text='\t'.join(COLUMNS)+'\n'+'\t'.join(r[k] for k in COLUMNS)+'\n'
        parsed=read_records(text,{'S'});self.assertTrue(self.engine([s],parsed).done('S'))
        for tail in ['r2\tS\tCHECK\t2\tS1\t2026-11-11T00:00:00Z',
                     'r2\tS\tCHECK\t3\tS1\t2026-11-11T00:00:00Z\tPASS\tfinding\t'+'a'*64+'\twriter']:
            self.assertFalse(self.engine([s],read_records(text+tail+'\n',{'S'})).done('S'))
    def test_check_command_and_reviewed_record_and_derived(self):
        s=slice_('S');r=self.command(s);self.assertTrue(self.engine([s],[r]).done('S'))
        for kw in [dict(command='other'),dict(exit_code=1),dict(run_id='')]:
            self.assertFalse(self.engine([s],[self.command(s,**kw)]).done('S'))
        d=slice_('D',order=2,evidence_type='derived',depends_on=['S'])
        self.assertTrue(self.engine([s,d],[self.command(s),rec('D')]).done('D'))
        self.assertFalse(self.engine([s,d],[rec('D')]).done('D'))
        s['evidence_type']='reviewed_record'
        a=dict(slice_id='S',outcome='PASS',author={'agent':'Codex','instance':'writer'},review_url='review')
        r=rec('S',**self.p.save('finding',a))
        review=dict(slice_id='S',sha256=r['evidence_sha256'],outcome='PASS',acceptance=s['acceptance'],reviewer={'agent':'Claude','model':'opus','instance':'reader'})
        self.p.save('review',review);self.assertTrue(self.engine([s],[r]).done('S'))
        review['reviewer']['instance']='writer';self.p.save('review',review);self.assertFalse(self.engine([s],[r]).done('S'))
    def test_j_title_body_and_ext_whole_branch_identity(self):
        p={'title':'fix (CODE)','body':'(CODE)','head':{'ref':'codex/impl-code'}}
        self.assertTrue(identifies(p,'CODE'));p['body']='';self.assertFalse(identifies(p,'CODE'))
        self.assertTrue(identifies(p,'CODE',True));p['title']='other'
        for branch,expected in [('codex/Impl-CoDe',True),('codex/impl-code-extra',False),('codex/fix-code',True),('codex/no-code',False)]:
            p['head']['ref']=branch;self.assertEqual(identifies(p,'CODE',True),expected)
    def test_k_admission_gate_requires_named_owner_done(self):
        owner=slice_('OWN',kind='OWNER');s=slice_('S',kind='PR',order=2,owner_gate='approval',owner_gate_stage='admission',owner_gate_item='OWN')
        self.p.owner.answers['OWN']=dict(**{'class':'a'},answer='نعم',question='OWN',block='OWNER')
        self.assertIsNone(self.engine([owner,s],[rec('OWN',kind='OWNER')]).admission_problem(s))
        self.assertIsNotNone(self.engine([owner,s]).admission_problem(s))
        del s['owner_gate_item'];self.assertIsNotNone(self.engine([owner,s]).admission_problem(s))
    def test_m_exact_head_scope_check_never_carries_forward(self):
        c=slice_('SCOPE');s=slice_('S',kind='PR',order=2,merge_gate_check='SCOPE');p,r=self.pr_fixture(s)
        cr=self.command(c,head=p['head']['sha'])
        self.assertTrue(self.engine([s,c],[cr]).merge_checks(s,p))
        cr=self.command(c,head='f'*40);e=self.engine([s,c],[cr]);self.assertFalse(e.merge_checks(s,p))
        self.assertIn('route exact diff to owner',str(e.problems))
    def test_v_completion_requires_review_ci_gate_assessment_and_owner_exact_head(self):
        s=slice_('S',kind='PR');p,r=self.pr_fixture(s);e=self.engine([s]);self.assertTrue(e.done('S'))
        for field in ['green','gate_rows']:
            old=getattr(self.p,field);setattr(self.p,field,False if field=='green' else [])
            self.assertFalse(self.engine([s]).done('S'));setattr(self.p,field,old)
        for mutate in [lambda x:x.pop('agreement'),lambda x:x.update(author_assessment={}),lambda x:x['independent_review'].update(head='f'*40),lambda x:x['independent_review']['reviewer'].update(instance='writer')]:
            bad=copy.deepcopy(r);mutate(bad);self.publish(p,bad);self.assertFalse(self.engine([s]).done('S'))
        self.publish(p,r);self.p.paths=['.github/workflows/a.yml','a.txt'];s['expected_files']=list(self.p.paths);self.p.owner.exact_ok=False
        self.assertFalse(self.engine([s]).done('S'));self.p.owner.exact_ok=True;self.assertTrue(self.engine([s]).done('S'))
        self.p.paths=['AGENTS.md','a.txt'];p['merged_at']=None
        self.assertFalse(complete(p,s,self.engine([s]),require_merged=False))
    def test_o_both_beta_branches_and_no_reset_close_together(self):
        groups={'staging':['OWN-BETA-PROD-BRANCH','OWN-BETA-PROD-SETUP'],
                'production':['OWN-PROD-ADMIN-BOOTSTRAP','OWN-PROD-DATA','OWN-STORE-URLS-PROD']}
        for answer,ids in groups.items():
            self.p.owner.answers['OWN-BETA-ENV']=dict(**{'class':'a'},answer=answer)
            slices=[slice_('OWN-BETA-ENV',kind='OWNER')]+[slice_(sid,kind='OWNER',order=n+2,conditional_on='OWN-BETA-ENV') for n,sid in enumerate(ids+[x+'-EXECUTED' for x in ids])]
            e=self.engine(slices,[rec('OWN-BETA-ENV',kind='OWNER')])
            self.assertTrue(all(e.done(s['slice_id']) for s in slices[1:]))
            self.p.owner.answers['OWN-BETA-ENV']['answer']='production' if answer=='staging' else 'staging'
            e=self.engine(slices,[rec('OWN-BETA-ENV',kind='OWNER')]);self.assertFalse(any(e.done(s['slice_id']) for s in slices[1:]))
        self.assertFalse(other_branch('OWN-BETA-PROD-BRANCH',{}))
        for source in ['OWN-BETA-ENV','OWN-SANDBOX-POLICY']:
            a={source:dict(**{'class':'a'},answer='staging' if source=='OWN-BETA-ENV' else 'no reset')}
            self.assertTrue(other_branch('OWN-BETA-SANDBOX-RESET',a));self.assertTrue(other_branch('OWN-BETA-SANDBOX-RESET-EXECUTED',a))
    def test_t_deferral_effects_only_authorized_optional_owner(self):
        s=slice_('OWNER-ZOHO-1',kind='OWNER',optional=True);p=dict(slices=[s],execution_policy={'deferral_effects':{'OWNER-ZOHO-1':{'jobs':['LR080-SYNC1'],'env_names':'Zoho'}}})
        e=Completion(p,[rec(s['slice_id'],kind='OWNER',outcome='DEFERRED')],self.p)
        self.p.owner.answers[s['slice_id']]=dict(**{'class':'a'},answer='DEFER')
        self.assertTrue(e.deferral_effects());self.p.owner.answers[s['slice_id']]['answer']='maybe later';self.assertEqual(e.deferral_effects(),{})
        s['optional']=False;self.p.owner.answers[s['slice_id']]['answer']='DEFER';self.assertEqual(e.deferral_effects(),{})


class CaseN(unittest.TestCase):
    def setUp(self):
        from sup.tests.test_owner_ledger_chain import OwnerChain
        fixture=OwnerChain();fixture.setUp();self.f=fixture
        self.ledger=fixture.ledger+'- 2026-11-11T09:00:00Z OWNER chat S Question: «S authorize action?» Answer verbatim: «نعم»\n'
        self.chain=fixture.text
        spec=importlib.util.spec_from_file_location('chain_n',SUP/'owner-ledger-chain.py');self.c=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.c)
        self.chain=self.c.encode(self.c.inventory(self.ledger,fixture.plan))
        self.owner=Owner(fixture.plan,lambda:self.ledger,lambda:self.chain,expected_head=self.c.decode(self.chain)[-1][3])
        self.row=rec('S',kind='OWNER',url='ledger:2026-11-11T09:00:00Z',digest=sha(self.ledger.splitlines()[-1].encode()))
    def test_n_chained_exact_question_and_answer_positive(self):
        self.assertEqual(self.owner.approved('S',self.row)['class'],'a')
    def test_n_github_paraphrase_class_c_insert_missing_and_changed_chain_refused(self):
        bad=dict(self.row,evidence_url='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1')
        with self.assertRaises(ValueError):self.owner.approved('S',bad)
        for old,new in [('Question: «S authorize action?»','Supervisor says owner approved S'),('OWNER chat S','SUPERVISOR quote S'),('نعم','لا')]:
            ledger=self.ledger;self.ledger=ledger.replace(old,new)
            with self.assertRaises(ValueError):self.owner.approved('S',self.row)
            self.ledger=ledger
        self.chain=self.f.text
        with self.assertRaises(ValueError):self.owner.approved('S',self.row)


class CaseVY(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory();self.root=Path(self.t.name);self.repo=self.root/'repo';git_repo(self.repo)
        commit(self.repo,'a.txt','base\n');sh(self.repo,'git','checkout','-qb','topic');commit(self.repo,'a.txt','fix\n');self.h=sh(self.repo,'git','rev-parse','HEAD')
        sh(self.repo,'git','checkout','-q','main');commit(self.repo,'other.txt','main\n');sh(self.repo,'git','update-ref','refs/remotes/origin/main','HEAD')
        sh(self.repo,'git','checkout','-q','topic');sh(self.repo,'git','merge','--no-ff','-qm','update main','main');self.m=sh(self.repo,'git','rev-parse','HEAD')
        self.git=lambda *a:subprocess.run(['git','-C',str(self.repo),*a],capture_output=True,text=True)
    def tearDown(self):self.t.cleanup()
    def test_v_git_update_branch_proof_and_non_merge_negative(self):
        self.assertTrue(merge_only(self.git,self.h,self.m))
        commit(self.repo,'a.txt','new fix\n');new=sh(self.repo,'git','rev-parse','HEAD');self.assertFalse(merge_only(self.git,self.h,new))
        def wrong(*a):
            if a[0]=='merge-tree':return subprocess.CompletedProcess(a,0,'f'*40+'\n','')
            return self.git(*a)
        self.assertFalse(merge_only(wrong,self.h,self.m))
    def test_y_records_require_archive_correct_head_branch_mode(self):
        raw=b'actual gate output';digest=sha(raw);stamp='2026-11-11T00:00:00Z'
        from sup.tests.gate_manifest_fixture import document
        with tempfile.TemporaryDirectory() as d:
            log=Path(d)/'log';log.write_bytes(raw);manifest=json.dumps(document(self.h,log)).encode()
        rows=gate_rows('\t'.join([stamp,self.h,'topic',digest,'heavy','archive'])+'\n',lambda p:manifest if str(p).endswith('.manifest.json') else raw)
        pr=dict(head={'sha':self.m,'ref':'topic'},title='(S)',merged_at='now',merge_commit_sha='d'*40)
        self.assertTrue(gate_pass(pr,rows,self.git))
        for key,value in [('branch','other'),('head','f'*40),('mode','light')]:
            self.assertFalse(gate_pass(pr,[dict(rows[0],**{key:value})],self.git))
        with self.assertRaises(ValueError):gate_rows('\t'.join([stamp,self.h,'topic',digest,'heavy','archive'])+'\n',lambda p:b'changed')
        post=dict(head=pr['merge_commit_sha'],branch='main',mode='post-merge-main')
        self.assertTrue(gate_pass(pr,[post],self.git));post['mode']='heavy';self.assertFalse(gate_pass(pr,[post],self.git))
    def test_y_named_local_exception_still_cannot_waive_excluded_family(self):
        pr=dict(head={'sha':self.m,'ref':'topic'},title='(S)',merged_at='now',merge_commit_sha='d'*40)
        self.assertTrue(gate_pass(pr,[],self.git,exception=True))
        self.assertFalse(gate_pass(dict(pr,title='(SERVER-SPLIT-X)'),[],self.git,excluded=['SERVER-SPLIT'],exception=True))
    def test_y_light_only_anchored_20a_no_20b_and_excluded_families(self):
        owner=FakeOwner();pr=dict(title='fix (S)',user={'login':'bot'})
        good='- 2026-11-11T00:00:00Z OWNER chat LIGHT-GATE Question: «'+__import__('light_gate_policy').QUESTION+'» Answer verbatim: «نعم»'
        owner.lines=[good];self.assertTrue(light_basis(owner,pr,[]));self.assertFalse(light_basis(owner,dict(pr,title='(SERVER-SPLIT-X)'),['SERVER-SPLIT']))
        for text in [good.replace('(20a)','(20b)'),good.replace('(20a)','(20a) (20b)'),good.replace('OWNER chat LIGHT-GATE ','SUPERVISOR quote OWNER chat LIGHT-GATE '),good.replace('LIGHT-GATE ','LIGHT-GATE-2T ')]:
            owner.lines=[text];self.assertFalse(light_basis(owner,pr,[]))


class CaseG(unittest.TestCase):
    def test_g_each_part_exact_commit_two_non_author_reviews_and_every_case(self):
        with tempfile.TemporaryDirectory() as d:
            tool=Path(d)/'tool';tool.write_text('source');path=Path(d)/'receipt.json'
            r=dict(status='FINAL',plan_sha256=APPROVED,files={str(tool):sha(tool.read_bytes())},parts=[],cases={c:{h:dict(exit_code=0,evidence='log',sha256='a'*64) for h in ['positive','negative']} for c in 'abcdefghijklmnopqrstuvwxyz'})
            # G148: reviews certify this exact final file inventory.
            for part in sorted(PARTS):
                r['parts'].append(dict(id=part,commit='a'*40,author={'agent':'Codex','model':'sol','instance':'writer'},assessment={'commit':'a'*40,'instance':'writer','complete':True},reviews=[dict(commit='a'*40,outcome='PASS',files_sha256=sha(json.dumps(r['files'],sort_keys=True,separators=(',',':')).encode()),evidence={'url':'review','sha256':'a'*64},reviewer={'agent':agent,'model':agent+' model','instance':agent+' reader'}) for agent in ['Claude','Codex']]))
            def check(x):path.write_text(json.dumps(x));return verify_receipt(path,[tool])
            self.assertEqual(check(r),[])
            changes=[lambda x:x['cases'].pop('k'),lambda x:x['cases']['g'].pop('negative'),lambda x:x['parts'][0]['reviews'].pop(),
                     lambda x:x['parts'][0]['reviews'][0]['reviewer'].update(instance='writer'),lambda x:x['parts'][0]['reviews'][0].update(commit='b'*40),
                     lambda x:x['parts'][0].update(assessment={}),lambda x:x['parts'][0]['reviews'][0]['reviewer'].update(agent='Codex')]
            for mutate in changes:
                bad=copy.deepcopy(r);mutate(bad);self.assertTrue(check(bad))


if __name__=='__main__':unittest.main()
