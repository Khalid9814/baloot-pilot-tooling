"""Private terminal engine fixture: actual local Git, custody and GH executable.

Only the external GitHub wire is synthetic. Fixture admission uses production
serializers, but does not qualify Completion/Owner gates or manufacture PASS.
Missing source plans deliberately keep Completion false throughout these tests.
"""
import copy
from contextlib import ExitStack
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch

TREE=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(TREE/'sup'))
from task_close import engine,identity,records
from plan_next_parts import pr_binding
import task_custody
from sup.tests import task_source_controller

REPO='Khalid9814/baloot-platform'


def gh_main():
    """Actual executable fixture; unknown routes remain rejected by old shim."""
    args=sys.argv[1:]
    if args[:2]==['pr','create'] and '--body-file' in args:
        index=args.index('--body-file');raw=Path(args[index+1]).read_text()
        args=args[:index]+args[index+2:]+['--body',raw];sys.argv=[sys.argv[0],*args]
    data=json.loads(Path(os.environ['E2E_GITHUB_DB']).read_text())
    endpoint=next((s for s in args if s.startswith('repos/')),None)
    prefix='repos/'+REPO+'/'
    route=endpoint[len(prefix):] if endpoint and endpoint.startswith(prefix) else None
    fault=data.get('terminal_faults',{}).get(route)
    if fault:
        if fault=='unreadable':raise SystemExit('injected external terminal transport failure')
        print('{truncated');return
    if args and args[0]=='api' and route and route.startswith('pulls/'):
        number=route.split('/')[1]
        row=data.get('extra_prs',{}).get(number)
        if row is not None and route=='pulls/'+number:
            with open(os.environ['E2E_GH_TRANSCRIPT'],'a') as log:log.write(json.dumps(args)+'\n')
            print(json.dumps(row));return
    from sup.tests.task_close_fixture import github_main
    github_main()


class EngineFixture:
    def __init__(self,*,unbound=False):
        self.cleanups=ExitStack()
        try:self.initialize(unbound=unbound)
        except BaseException:
            self.cleanups.close();raise

    def addCleanup(self,callback,*args):self.cleanups.callback(callback,*args)

    def initialize(self,*,unbound):
        self.source_fd=task_source_controller.hold(self)
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.state=self.root/'baloot-state';self.state.mkdir()
        self.repo=self.root/'repo';self.repo.mkdir()
        self.bin=self.root/'bin';self.bin.mkdir()
        self.run=self.root/'baloot-runs/prep1.engine';(self.run/'repo/.autopilot').mkdir(parents=True)
        from sup.tests.task_close_fixture import owned_run
        self.cleanups.enter_context(owned_run(self.run))
        self.db_path=self.root/'github.json'
        self.env=dict(BALOOT2_SHADOW='0',BALOOT_STATE=str(self.state),
            BALOOT_HOST='khalidWorks',PATH=str(self.bin)+':'+os.environ['PATH'],
            E2E_CLOSE_TREE=str(TREE),E2E_CLOSE_REPO=str(self.repo),
            E2E_GITHUB_DB=str(self.db_path),E2E_GH_TRANSCRIPT=str(self.root/'gh.jsonl'),
            GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',PYTHONDONTWRITEBYTECODE='1')
        self.environment=patch.dict(os.environ,self.env);self.environment.start()
        self.addCleanup(self.environment.stop)
        shim=self.bin/'gh'
        shim.write_text('#!'+sys.executable+'\nimport sys\nsys.path[:0]='+
            repr([str(TREE),str(TREE/'sup')])+'\n'+
            'from sup.tests.task_close_engine_fixture import gh_main\ngh_main()\n')
        shim.chmod(0o755)
        self.git('init','--bare','-q','-b','main',str(self.root/'origin.git'))
        self.git('-C',str(self.repo),'init','-q','-b','main')
        self.git('-C',str(self.repo),'config','user.name','Terminal fixture')
        self.git('-C',str(self.repo),'config','user.email','fixture@example.invalid')
        (self.repo/'docs').mkdir();(self.repo/'docs/x.md').write_text('base\n')
        self.git('-C',str(self.repo),'add','.');self.git('-C',str(self.repo),'commit','-qm','base')
        self.base=self.git('-C',str(self.repo),'rev-parse','HEAD').strip()
        self.git('-C',str(self.repo),'checkout','-qb','codex/s1')
        (self.repo/'docs/x.md').write_text('base\nfixture\n')
        self.git('-C',str(self.repo),'commit','-qam','task (S1)')
        self.head=self.git('-C',str(self.repo),'rev-parse','HEAD').strip()
        self.git('-C',str(self.repo),'checkout','-q','main')
        self.git('-C',str(self.repo),'merge','--ff-only','-q','codex/s1')
        self.git('-C',str(self.repo),'remote','add','origin',str(self.root/'origin.git'))
        self.git('-C',str(self.repo),'push','-q','origin','main','codex/s1')
        self.git('-C',str(self.repo),'fetch','-q','origin','main')
        self.packet='TASK_CODE: S1\nEXPECTED_FILES: ["docs/x.md"]\nMEASURED_BASE: '+self.base+'\n'
        self.lease=task_custody.reserve_task(self.state,self.packet,'khalidWorks',os.getpid())
        fields=dict(branch='codex/s1',run=str(self.run),phase='branching' if unbound else 'bound')
        if not unbound:fields['pr']=7
        self.lease=task_custody.update(self.state,'S1',self.lease['generation'],holder=records.context(self.lease),**fields)
        # reserve_task owns this exact inode/stamp. Rewriting identical bytes
        # here would invalidate its real captured mtime/ctime preimage.
        if (self.state/'task-leases/S1.md').read_bytes()!=self.packet.encode():
            raise ValueError('actual reserve did not publish the expected fixture packet')
        self.admitted=pr_binding.admission(dict(slice_id='S1',packet_hash=records.packet(self.lease),agreement=None),self.packet.encode())
        pr_binding.atomic(pr_binding.receipt_path(self.state,'S1'),pr_binding.encode(self.admitted))
        self.pr=dict(number=7,html_url='https://github.com/'+REPO+'/pull/7',state='open',
            title='fixture (S1)',body='(S1)\n'+pr_binding.provenance(self.admitted),
            created_at='2026-11-13T00:00:00Z',updated_at='2026-11-13T00:01:00Z',
            merged=False,merged_at=None,merge_commit_sha=None,
            head=dict(sha=self.head,ref='codex/s1',repo=dict(full_name=REPO)),
            base=dict(sha=self.base,ref='main',repo=dict(full_name=REPO)))
        self.write_db(dict(created=not unbound,pr=self.pr,extra_prs={},terminal_faults={},
                           merge_sha=self.head,merges=0,comments={},files=[dict(filename='docs/x.md')]))
        if not unbound:
            self.bind('S1',7,self.packet,self.head,'codex/s1');self.terminal()

    def cleanup(self):
        self.cleanups.close()

    def git(self,*args):
        return subprocess.run(['/usr/bin/git',*args],capture_output=True,text=True,check=True,
                              env=dict(os.environ)).stdout

    def put(self,name,value,*,text=False):
        path=self.state/name;path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(value if text else json.dumps(value));return path

    def read(self,name):return json.loads((self.state/name).read_text())
    def db(self):return json.loads(self.db_path.read_text())
    def write_db(self,value):self.db_path.write_text(json.dumps(value))

    def bind(self,sid,pr,packet,head,branch):
        row=dict(number=pr,state='OPEN',headRefOid=head,headRefName=branch,baseRefName='main',
                 body=self.db()['pr']['body'] if pr==7 else self.db()['extra_prs'][str(pr)]['body'])
        path=self.root/(sid+'.md');path.write_text(packet)
        return pr_binding.bind(self.state,sid,path,pr,row,head,branch,'main')

    def terminal(self,*,merged=False,merge_sha=None):
        data=self.db();data['pr'].update(state='closed',merged=merged,
            merged_at='2026-11-13T00:01:00Z' if merged else None,
            merge_commit_sha=(merge_sha or self.head) if merged else None)
        self.write_db(data)

    def close(self,pr=7):
        return engine.close_pr(self.state,pr,self.repo,plan=self.root/'missing-source-plan.json',
            completions=self.root/'missing-completions.tsv',locks=self.root/'locks')

    def prepare(self):
        observed=identity.observe(self.repo,7)
        return engine.prepare(self.state,records.task(self.state,'S1'),observed,engine.monotonic())

    def replay(self,event):
        return engine.replay(self.state,event,self.repo,plan=self.root/'missing-source-plan.json',
            completions=self.root/'missing-completions.tsv',locks=self.root/'locks')

    def initial(self):
        (self.run/'repo/.autopilot/task-packet.md').write_text(self.packet)
        # A real retained checkout supplies initial_save's current head.
        self.git('-C',str(self.run/'repo'),'init','-q')
        self.git('-C',str(self.run/'repo'),'fetch','-q',str(self.root/'origin.git'),'main')
        self.git('-C',str(self.run/'repo'),'reset','--hard','-q','FETCH_HEAD')
        values={name:'' for name in task_custody.INITIAL_FIELDS}
        values.update(W=str(self.run),SLOT='1',PLAN_NEXT='S1',TASK_WORK_BRANCH='codex/s1',
                      TASK_BASE_BRANCH='main',TASK_LEASE_RECORD=json.dumps(self.lease))
        path=task_custody.initial_save(self.state,values)
        return path,json.loads(path.read_text())

    def second(self):
        packet='TASK_CODE: S2\nEXPECTED_FILES: ["docs/other.md"]\nMEASURED_BASE: '+self.base+'\n'
        lease=task_custody.reserve_task(self.state,packet,'khalidWorks',os.getpid())
        task_custody.update(self.state,'S2',lease['generation'],holder=records.context(lease),branch='codex/s2',pr=8,phase='bound')
        admitted=pr_binding.admission(dict(slice_id='S2',packet_hash=records.packet(lease),agreement=None),packet.encode())
        pr_binding.atomic(pr_binding.receipt_path(self.state,'S2'),pr_binding.encode(admitted))
        data=self.db();pr=copy.deepcopy(data['pr'])
        pr.update(number=8,html_url='https://github.com/'+REPO+'/pull/8',title='fixture (S2)',
                  body='(S2)\n'+pr_binding.provenance(admitted),state='closed',merged=False,
                  merged_at=None,merge_commit_sha=None)
        pr['head']['ref']='codex/s2';data['extra_prs']['8']=pr;self.write_db(data)
        self.bind('S2',8,packet,self.head,'codex/s2')
        return lease

    def create_unbound(self):
        """Actual production create/receipt at a declared external GH boundary."""
        from repair_lifecycle.creation import create
        self.git('-C',str(self.repo),'checkout','-q','codex/s1')
        saved=self.lease['identity']
        request=dict(task_code='S1',task_generation=self.lease['generation'],
            packet_sha256=records.packet(self.lease),host=self.lease['host'],
            pid=saved['pid'],boot=saved['boot'],created=saved['created'],repo=REPO,
            branch='codex/s1',head=self.head,base='main',title=self.pr['title'],
            body=self.pr['body'],labels=['autopilot','autopilot:preparing'])
        result=create(self.state,request)
        self.bind('S1',7,self.packet,self.head,'codex/s1');self.terminal()
        return result
