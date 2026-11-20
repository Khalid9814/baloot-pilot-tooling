"""Actual mergegate command, temp Git graph and fetched plain comment evidence."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from plan_records import sha
SUP=Path(__file__).resolve().parents[1]
BASE='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'

class RuntimeMerge(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.env=dict(os.environ,BALOOT2_SHADOW='0',GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@local',GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@local')
        self.git('init','-q','--bare','-b','main',str(self.root/'origin.git'),cwd=self.root)
        self.git('clone','-q',str(self.root/'origin.git'),str(self.root/'repo'),cwd=self.root)
        self.repo=self.root/'repo';file=self.repo/getattr(self,'fixture_path','a.txt');file.parent.mkdir(parents=True,exist_ok=True);file.write_text('base\n');self.git('add','.');self.git('commit','-qm','base');self.git('push','-q','origin','HEAD:main')
        self.git('checkout','-qb','topic');file.write_text('feature\n');self.git('commit','-qam','feature');self.head=self.git('rev-parse','HEAD').strip()
        self.git('push','-q','origin','HEAD:refs/pull/7/head')
        self.state=self.root/'state';self.state.mkdir();(self.state/'enforce-merge-record').write_text('enforce\n');(self.state/'plan-packets').mkdir()
        # G054/G057 cache real immutable attempts within this fixture's GitHub universe.
        self.env['BALOOT_CHECKS_CACHE']=str(self.root/'checks-cache')
        (self.state/'plan-packets/S.md').write_text('TASK_CODE: S\nEXPECTED_FILES: ["a.txt"]\n')
        self.comments={}
        self.pr=dict(number=7,state='open',title='fix (S)',body='(S)',created_at='2026-11-10T00:00:00Z',user=dict(login='fixture'),head=dict(sha=self.head,ref='topic',repo=dict(full_name='Khalid9814/baloot-platform')),base=dict(ref='main',repo=dict(full_name='Khalid9814/baloot-platform'),sha=self.git('rev-parse','origin/main').strip()))
        self.data=dict(pr=self.pr,comments={},files=[dict(filename=getattr(self,'fixture_path','a.txt'))])
        self.bin=self.root/'bin';self.bin.mkdir()
        # F030: canonical origin observation; all fetches still target the local bare fixture.
        git_shim=self.bin/'git';git_shim.write_text('#!/bin/bash\noriginal=("$@"); while [ "${1:-}" = -c ] || [ "${1:-}" = -C ]; do shift 2; done; if [ "$*" = "remote get-url origin" ]; then echo https://github.com/Khalid9814/baloot-platform.git; elif [ "${1:-}" = fetch ]; then exec /usr/bin/git -c "url.$FIXTURE_ORIGIN.insteadOf=https://github.com/Khalid9814/baloot-platform.git" "${original[@]}"; else exec /usr/bin/git "${original[@]}"; fi\n');git_shim.chmod(0o755)
        gh=self.bin/'gh';gh.write_text('#!'+sys.executable+'\n'+GH_STUB);gh.chmod(0o755)
        self.env.update(PATH=str(self.bin)+':'+os.environ['PATH'],FIXTURE_DATA=str(self.root/'data.json'),FIXTURE_ORIGIN=str(self.root/'origin.git'),PUT_MARKER=str(self.root/'put'),PILOT_PLAN=str(self.root/'missing'))
        self.publish()
    def git(self,*args,cwd=None):
        return subprocess.run(['git',*args],cwd=cwd or self.repo,env=self.env,check=True,capture_output=True,text=True).stdout
    def publish_comment(self,value,url,*ignored):
        raw=json.dumps(value).encode();cid=int(url.rsplit('-',1)[1])
        self.comments[url]=dict(id=cid,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',updated_at='2026-11-11T00:00:00Z',user=dict(login='fixture'),body=raw.decode())
        return raw
    def reference(self,url,raw,**kw):
        return dict(published_url=url,published_sha256=sha(raw),comment_id=self.comments[url]['id'],updated_at=self.comments[url]['updated_at'],**kw)
    def publish(self):
        h=self.head;person=lambda agent,instance:dict(agent=agent,model=agent+'-fixture',instance=instance)
        record=dict(head=h,slice_id='S',objective='S',finding_sha256='c'*64,author=person('Codex','writer'),author_assessment=dict(complete=True),decisions=[])
        for n,agent,instance in [(1,'Claude','reader'),(2,'Codex','reader2')]:
            raw=self.publish_comment(dict(head=h,verdict='PASS',model=agent,reviewer=person(agent,instance)),BASE+str(n),'merge-decision',agent+':'+instance)
            record['decisions'].append(self.reference(BASE+str(n),raw,model=agent))
        raw=self.publish_comment(dict(head=h,slice_id='S',objective='S',sha256='c'*64,outcome='PASS',reviewer=person('Claude','reader')),BASE+'3','review','Claude:reader')
        record['independent_review']=self.reference(BASE+'3',raw)
        raw=self.publish_comment(dict(author=person('supervisor','sup'),scope=['a.txt']),BASE+'5','agreement','supervisor:sup')
        record['agreement']=dict(url=BASE+'5',sha256=sha(raw))
        from historical_checks import contract
        record['required_check_contract']=contract(self.pr,'S',[dict(context='quality')],[])
        raw=self.publish_comment(record,BASE+'4','merge-record','Codex:writer')
        self.pr['body']='(S)\nMERGE_RECORD: '+BASE+'4 '+sha(raw)
        self.data['comments']=self.comments
        from sup.tests import review_fixture,ci_fixture
        c=dict(id=18,created_at='2026-11-11T00:00:00Z',updated_at='2026-11-11T00:00:00Z',body='Claude review PASS at head '+h)
        self.data['head_comments']=[c]
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return self.pr
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return self.data['head_comments']
            if endpoint.startswith('issues/comments/'):
                return next(c for c in self.comments.values() if str(c['id'])==endpoint.split('/')[-1])
            raise ValueError(endpoint)
        review_fixture.install(self.state,c,7,h,metadata=self.pr,api=api,context='CI (pull_request) / quality')
        (self.state/'sup-reviewed').write_text(f'7 {h} pid {c["html_url"]} 18 {c["updated_at"]}\n')
        ci=ci_fixture.install(self.state,h,context='CI (pull_request) / quality')
        self.data['ci_meta']=json.loads(ci.strip().split('\t')[4])
        (self.root/'data.json').write_text(json.dumps(self.data))
        log=self.root/'gate.log';log.write_text('actual fixture local gate pass\n')
        from sup.tests.gate_manifest_fixture import write as gate_manifest
        gate_manifest(log,self.head)
        subprocess.run([sys.executable,str(SUP/'record-gate-pass.py'),'--state',str(self.state),'--head',h,'--branch','topic','--log',str(log),'--mode','heavy'],check=True,capture_output=True)
    def gate_then_fake_put(self):
        # G005: completion moved into final_authorization; use its shared command.
        from merge_slot import completion_command
        checked=subprocess.run(completion_command(self.state,7,self.repo),env=self.env,capture_output=True,text=True)
        if checked.returncode:return checked
        put=subprocess.run(['gh','api','-X','PUT','fixture'],env=self.env,capture_output=True,text=True)
        # Preserve checker diagnostics as the former single shell process did.
        return subprocess.CompletedProcess(put.args,put.returncode,checked.stdout+put.stdout,checked.stderr+put.stderr)
    def test_missing_plan_full_current_head_completion_then_stale_review_refusal(self):
        result=self.gate_then_fake_put();self.assertEqual(result.returncode,0,result.stderr);self.assertTrue((self.root/'put').exists())
        (self.root/'put').unlink()
        self.git('commit','-q','--allow-empty','-m','same patch new head');self.head=self.git('rev-parse','HEAD').strip();self.git('push','-q','origin','HEAD:refs/pull/7/head')
        self.pr['head']['sha']=self.head;(self.root/'data.json').write_text(json.dumps(self.data))
        result=self.gate_then_fake_put();self.assertNotEqual(result.returncode,0);self.assertFalse((self.root/'put').exists())
    def test_actual_review_state_refuses_comment_edited_after_mark(self):
        url='https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-18'
        stamp='2026-11-11T00:00:00Z'
        c=dict(id=18,html_url=url,issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/7',created_at=stamp,updated_at=stamp,user=dict(login='fixture'),body='Claude review PASS at head '+self.head)
        self.data['head_comments']=[c]
        from sup.tests import review_fixture
        def api(endpoint,pages=False):
            if endpoint=='pulls/7':return self.pr
            if endpoint.startswith('pulls/7/comments'):return []
            if endpoint.startswith('issues/7/comments'):return self.data['head_comments']
            if endpoint.startswith('issues/comments/'):
                return next(c for c in self.comments.values() if str(c['id'])==endpoint.split('/')[-1])
            raise ValueError(endpoint)
        review_fixture.install(self.state,c,7,self.head,metadata=self.pr,api=api,context='CI (pull_request) / quality')
        (self.state/'sup-reviewed').write_text(f'7 {self.head} pid {url} 18 {stamp}\n')
        script='D="$1"; S="$2"; source "$D/mergegate.sh"; review_state 7 "$3"'
        def state():
            (self.root/'data.json').write_text(json.dumps(self.data))
            return subprocess.run(['bash','-c',script,'_',str(SUP.parent),str(self.state),self.head],env=self.env,capture_output=True,text=True).stdout.strip()
        self.assertEqual(state(),'PASS '+url)
        c['updated_at']='2026-11-11T00:01:00Z'
        self.assertEqual(state(),'error')
    def test_lost_installed_plan_refuses_put(self):
        from enforce_plan import load
        path=Path(self.env['PILOT_PLAN']);path.write_text(json.dumps(dict(slices=[],execution_policy={})))
        load(path,self.state);path.unlink()
        result=self.gate_then_fake_put();self.assertNotEqual(result.returncode,0);self.assertFalse((self.root/'put').exists())
        self.assertEqual(json.loads((self.state/'enforcement-plan-alert.json').read_text())['severity'],'CRIT')
    def test_published_comment_edit_refuses_put(self):
        c=self.data['comments'][BASE+'1'];c['updated_at']='2026-11-11T00:01:00Z'
        (self.root/'data.json').write_text(json.dumps(self.data))
        result=self.gate_then_fake_put();self.assertNotEqual(result.returncode,0);self.assertFalse((self.root/'put').exists())
    def test_missing_plan_observe_detects_outside_main_and_any_diff_regate(self):
        def observe():
            return subprocess.run([sys.executable,str(SUP/'merge_enforcement.py'),'observe','--repo',str(self.repo),'--state',str(self.state),'--plan',str(self.root/'missing')],env=self.env,capture_output=True,text=True)
        first=observe();self.assertEqual(first.returncode,0,first.stderr)
        self.git('checkout','-q','main');(self.repo/'a.txt').write_text('outside change\n');self.git('commit','-qam','outside');self.git('push','-q','origin','main')
        second=observe();self.assertEqual(second.returncode,0,second.stderr)
        self.assertTrue((self.state/'regate-7').exists())
        self.assertTrue((self.state/'enforcement-outside-merges.json').exists())

GH_STUB=r'''import json,os,sys
from pathlib import Path
a=sys.argv[1:]
plain_print=print
def print(*values,**kwargs):
 if "--include" in a:
  plain_print("HTTP/1.1 200 OK")
  plain_print('ETag: "fixture-etag"')
  plain_print("Content-Type: application/json")
  plain_print()
 plain_print(*values,**kwargs)
if "PUT" in a:Path(os.environ["PUT_MARKER"]).write_text("fake PUT");sys.exit(0)
d=json.loads(Path(os.environ["FIXTURE_DATA"]).read_text())
if "graphql" in a:
 print(json.dumps(dict(data=dict(repository=dict(pullRequest=dict(reviewThreads=d.get("threads",dict(pageInfo=dict(hasNextPage=False),nodes=[]))))))));sys.exit(0)
path=next((x for x in a if x.startswith("repos/")),"")
method=a[a.index("--method")+1] if "--method" in a else "GET"
if method=="POST" and path.endswith("/issues/7/comments"):
 value=json.load(sys.stdin);cid=max([c["id"] for c in d["comments"].values()]+[100])+1
 url="https://github.com/Khalid9814/baloot-platform/pull/7#issuecomment-"+str(cid)
 c=dict(id=cid,html_url=url,issue_url="https://api.github.com/repos/Khalid9814/baloot-platform/issues/7",created_at="2026-11-11T00:00:00Z",updated_at="2026-11-11T00:00:00Z",user=dict(login="fixture"),body=value["body"])
 d["comments"][url]=c;Path(os.environ["FIXTURE_DATA"]).write_text(json.dumps(d));print(json.dumps(c));sys.exit(0)
if method=="PATCH" and path.endswith("/pulls/7"):
 d["pr"].update(json.load(sys.stdin));Path(os.environ["FIXTURE_DATA"]).write_text(json.dumps(d));print(json.dumps(d["pr"]));sys.exit(0)
# audit11 b3-ledger G054: exact attempt identity and its immutable jobs endpoint.
if "/actions/runs?" in path:print("1\t10\tpull_request\t2026-11-11T00:00:00Z\tcompleted\tsuccess\tCI\turl\t1".replace("\t","\t"))
elif "/actions/runs/1/attempts/1/jobs?" in path:print("quality\tcompleted\t"+d.get("ci_conclusion","success")+"\turl\t"+json.dumps(d["ci_meta"]))
elif "/statuses?" in path:
 if "--include" in a:print("[]")
elif "/check-runs?" in path:print("[]")  # G010: complete empty external-check page
elif "/rules/branches/main" in path:print(json.dumps([dict(type="required_status_checks",parameters=dict(required_status_checks=[dict(context="quality")]))]))
elif "/issues/7/comments?" in path:print(json.dumps([d.get("head_comments",[])+[c for c in d["comments"].values() if c["issue_url"].endswith("/issues/7")]] if "--slurp" in a else d.get("head_comments",[])+[c for c in d["comments"].values() if c["issue_url"].endswith("/issues/7")]))
elif "/issues/comments/" in path:
 n=path.split("/issues/comments/")[1].split("?")[0];print(json.dumps(next(c for u,c in d["comments"].items() if u.endswith("issuecomment-"+n))))
elif "/pulls/7/files" in path:print(json.dumps([d["files"]] if "--slurp" in a else d["files"]))
elif "/pulls/7/comments" in path:print("[]")
elif "/pulls/7" in path:print(json.dumps(d["pr"]))
elif "/pulls?state=open" in path:print(json.dumps([[d["pr"]]] if "--slurp" in a else [d["pr"]]))
else:sys.stderr.write("unexpected fixture GH read: "+str(a));sys.exit(1)
'''
