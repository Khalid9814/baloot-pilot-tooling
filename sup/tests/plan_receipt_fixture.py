"""Modern qualification artifacts with real chained approval, entirely offline.

Only immutable approved fixture source and external Git/GitHub transports are
substituted. The production executable, receipt, artifact and Owner verifiers run.
"""
from contextlib import contextmanager,ExitStack
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from plan_records import sha
import plan_receipt
from plan_evidence import Provider
from sup.tests.test_owner_ledger_chain import CHAIN
from sup.tests import owner_fixture

ROOT=Path(__file__).resolve().parents[2]
_RUN=subprocess.run
STAMP='2026-11-11T08:05:41Z'
BASE_URL='https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-'


class Qualification:
    def __init__(self,root,approved_source,files=None,pilot=ROOT,legacy=()):
        self.root=Path(root);self.root.mkdir(parents=True,exist_ok=True)
        self.tasks=self.root/'tasks';self.tasks.mkdir()
        self.repo=self.root/'parts';self.repo.mkdir()
        self.approved_source=bytes(approved_source);self.approved_sha256=sha(self.approved_source)
        self.plan=dict(json.loads(self.approved_source),_source_sha256=self.approved_sha256)
        # db89728 makes owner-override diagnostics durable. Keep that state
        # private while the real receipt verifier inventories the actual code.
        self.pilot=self.root/'pilot';self.pilot.mkdir()
        (self.pilot/'baloot-state').mkdir()
        for source in Path(pilot).iterdir():
            if source.name in ('sup','hooks') or (source.is_file() and source.suffix in ('.py','.sh','.json')):
                (self.pilot/source.name).symlink_to(source)
        self.legacy=[self.pilot/Path(path).relative_to(pilot) for path in legacy]
        self.files=list(files) if files is not None else plan_receipt.inventory(self.pilot,self.legacy)
        self.comments={};self.path=self.root/'receipt.json'
        self.git('init','-q');self.git('config','user.name','qualification fixture');self.git('config','user.email','fixture@example.test')
        commits={}
        for index,part in enumerate(sorted(plan_receipt.PARTS)):
            (self.repo/'part.txt').write_text(part+'\n');self.git('add','part.txt');self.git('commit','-qm',part)
            commits[part]=self.git('rev-parse','HEAD').strip()
        inventory={str(file):sha(Path(file).read_bytes()) for file in self.files}
        identity=sha(json.dumps(inventory,sort_keys=True,separators=(',',':')).encode())
        parts=[]
        for part,commit in commits.items():
            author=dict(agent='Codex',model='fixture-writer',instance=part+'-author')
            reviews=[]
            for agent in ('Claude','Codex'):
                review=dict(commit=commit,outcome='PASS',files_sha256=identity,
                    reviewer=dict(agent=agent,model='fixture-'+agent,instance=part+'-'+agent+'-non-author'))
                url,raw=self.artifact(review)
                reviews.append(dict(review,evidence=dict(url=url,sha256=sha(raw))))
            parts.append(dict(id=part,commit=commit,author=author,
                assessment=dict(commit=commit,instance=author['instance'],complete=True),reviews=reviews))
        cases={}
        for case in 'abcdefghijklmnopqrstuvwxyz':
            cases[case]={}
            for phase in ('positive','negative'):
                consequence='allow' if phase=='positive' else 'refuse'
                probe=dict(version=1,case=case,phase=phase,files_sha256=identity,part_commits=commits,
                    exit_code=0,command=['offline-qualification-fixture',case,phase],
                    mutation='fixture '+phase+' boundary for '+case,detector='case '+case+' observed admission boundary',
                    expected_consequence=consequence,observed_consequence=consequence)
                url,raw=self.artifact(probe)
                cases[case][phase]=dict(exit_code=0,evidence=url,sha256=sha(raw))
        approval=f'- {STAMP} OWNER chat PLAN-APPROVAL v53 Question: «Approve fixture plan sha256 {self.approved_sha256}?» Answer verbatim: «اعتمد الخطة»'
        env=owner_fixture.write(self.tasks,approval)
        (self.tasks/'claude-ledger.md').write_bytes(Path(env['LEDGER']).read_bytes())
        (self.tasks/'owner-answers.chain.tsv').write_bytes(Path(env['OWNER_CHAIN']).read_bytes())
        self.checkpoint=self.tasks/'owner-answers.chain.tsv.checkpoint.json'
        self.checkpoint.write_bytes(Path(env['OWNER_CHAIN_CHECKPOINT']).read_bytes())
        rows=CHAIN.decode((self.tasks/'owner-answers.chain.tsv').read_text())
        line=rows[-1][1].split('-')[0]
        self.document=dict(status='FINAL',plan_sha256=self.approved_sha256,plan_approval=f'ledger:{STAMP}#L{line}',
                           files=inventory,parts=parts,cases=cases)

    def git(self,*args):
        r=_RUN(['git','-C',str(self.repo),*args],capture_output=True,text=True,check=True)
        return r.stdout

    def artifact(self,value):
        raw=json.dumps(value,sort_keys=True).encode();cid=800000+len(self.comments)
        url=BASE_URL+str(cid)
        self.comments[cid]=dict(id=cid,body=raw.decode(),html_url=url,updated_at=STAMP,
            issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',user=dict(login='fixture-publisher'))
        return url,raw

    def write(self,path=None,document=None):
        path=Path(path or self.path);path.write_text(json.dumps(self.document if document is None else document))
        return path

    @contextmanager
    def activate(self,pn):
        original_api=Provider.api;previous_run=subprocess.run
        def api(provider,endpoint,*args,**kwargs):
            if endpoint.startswith('issues/comments/'):
                return copy.deepcopy(self.comments[int(endpoint.rsplit('/',1)[1])])
            return original_api(provider,endpoint,*args,**kwargs)
        def run(argv,*args,**kwargs):
            if isinstance(argv,list) and argv[:2]==['git','--git-dir=/home/khalid/work/ap3-tooling.git']:
                return _RUN(['git','--git-dir='+str(self.repo/'.git'),*argv[2:]],*args,**kwargs)
            return previous_run(argv,*args,**kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch.object(plan_receipt,'APPROVED',self.approved_sha256))
            stack.enter_context(patch.object(pn,'TASKS',self.tasks))
            stack.enter_context(patch.object(pn,'PILOT',self.pilot))
            stack.enter_context(patch.object(pn,'RECEIPT_FILES',self.legacy))
            stack.enter_context(patch.object(Provider,'api',api))
            stack.enter_context(patch.object(subprocess,'run',side_effect=run))
            stack.enter_context(patch.dict(os.environ,OWNER_CHAIN_CHECKPOINT=str(self.checkpoint),
                OWNER_CHAIN=str(self.tasks/'owner-answers.chain.tsv'),PILOT_EVIDENCE_TASKS=str(self.tasks)))
            yield self
