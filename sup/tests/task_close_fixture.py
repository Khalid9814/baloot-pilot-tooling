"""Declared external GH transport and refusal-only Completion test support.

The connected E2E remains the positive acceptance path. The small offline
provider below comes from the existing Completion suite; its synthetic evidence
is useful only for isolating refusals, never for qualifying terminal close.
"""
from contextlib import ExitStack,contextmanager
import fcntl
import json
import os
from pathlib import Path
import runpy
import shutil
import stat
import subprocess
import sys
from unittest.mock import patch


REPOSITORY = 'Khalid9814/baloot-platform'
SUP = Path(__file__).resolve().parents[1]
if str(SUP) not in sys.path:
    sys.path.insert(0,str(SUP))


@contextmanager
def producer_source(root):
    """The actual fixture controller holds its actual full source directory SH."""
    root=Path(root).resolve(strict=True)
    descriptor=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    try:
        fcntl.flock(descriptor,fcntl.LOCK_SH)
        with patch.dict(os.environ,TASK_PRODUCER_SOURCE_FD=str(descriptor)):
            yield descriptor
    finally:os.close(descriptor)


@contextmanager
def owned_run(run):
    """Export only a locator for a real held resource lease, never a proof flag."""
    from resource_lifetime import lease,inherited_fds
    with lease(run,owner=True) as shared:
        descriptors=tuple(dict.fromkeys((*inherited_fds(),shared.fileno())))
        with patch.dict(os.environ,PILOT_RESOURCE_FDS=','.join(map(str,descriptors))):
            yield shared


def prepare_scenario_run(scenario):
    """Before the first GO, use one owned checkout and canonical run binding."""
    run=scenario.root/'baloot-runs/prep1.recovery';run.mkdir(parents=True)
    scenario.stack.enter_context(owned_run(run))
    shutil.copytree(scenario.repo,run/'repo')
    shutil.copytree(scenario.work,run,dirs_exist_ok=True)
    scenario.work=run
    scenario.env['PILOT_RESOURCE_FDS']=os.environ['PILOT_RESOURCE_FDS']
    from task_close import records
    scenario.lease=scenario._scenario_api.task_custody.update(scenario.state,'S1',
        scenario.lease['generation'],holder=records.context(scenario.lease),
        run=str(run),branch='codex/s1',phase='branching')
    scenario.repo=run/'repo';scenario.args.repo=scenario.repo
    scenario.replay_provider.repo=scenario.repo
    scenario.env['PILOT_REPO']=str(scenario.repo)
    os.environ['PILOT_REPO']=str(scenario.repo)
    from task_close.producer_binding import capture
    observed=capture(scenario.lease['identity'])
    scenario._scenario_api.require(observed['schema']=='task-local-producer-binding/v1' and
        observed['source_fd']==scenario.source_fd and observed['actor']['pid']==os.getpid(),
        'source observation did not bind the actual controller directory descriptor')
    scenario._scenario_api.require(observed['source_profile_digest']==
        scenario.lease['source_profile_ref']['digest'],'actual controller source differs from canonical Task profile')
    report=scenario.work/'producer-source-observation.json'
    report.write_text(json.dumps(observed,indent=2)+'\n')
    scenario.artifact(report,scenario.state/'.task-close/source-profiles'/
        (scenario.lease['source_profile_ref']['digest']+'.json'))


def prepare_initial_fixture(case):
    """Only this positive new-producer fixture opts into source/run custody."""
    source=Path(__file__).resolve().parents[2]
    if case.root.is_relative_to(source):raise AssertionError('fixture runtime overlaps immutable source')
    case.task_stack=ExitStack();case.addCleanup(case.task_stack.close)
    case.task_stack.enter_context(patch.dict(os.environ,BALOOT2_SHADOW='0'))
    case.task_stack.enter_context(producer_source(source))
    case.task_stack.enter_context(owned_run(case.run))


def install_model_guard(scenario):
    """Observe actual external-model child isolation; never grant publication."""
    for name in ('codex','claude'):
        target=scenario.bin/name
        target.write_text('#!'+sys.executable+'\nimport sys\nsys.path.insert(0,'+
            repr(str(scenario._scenario_api.TREE))+')\n'+
            'from sup.tests.task_close_fixture import model_main\nmodel_main()\n')
        target.chmod(0o755)


def model_main():
    source=Path(__file__).resolve().parents[2];directory=source.stat();leaked=[]
    for name in os.listdir('/proc/self/fd'):
        try:info=os.fstat(int(name))
        except OSError:continue
        if stat.S_ISDIR(info.st_mode) and (info.st_dev,info.st_ino)==(directory.st_dev,directory.st_ino):
            leaked.append(int(name))
    observation=dict(pid=os.getpid(),source_locator_present='TASK_PRODUCER_SOURCE_FD' in os.environ,
                     source_directory_fds=leaked)
    audit=Path(os.environ['E2E_MODEL_TRANSCRIPT']).with_name('models-custody.jsonl')
    with audit.open('a') as stream:stream.write(json.dumps(observation)+'\n')
    if observation['source_locator_present'] or leaked:
        raise SystemExit('controller source locator/descriptor leaked to external model')
    original=source/'sup/tests/e2e/model.py'
    exec(compile(original.read_bytes(),str(original),'exec'),{'__name__':'__main__','__file__':str(original)})


def initial_command(case,script,now,fault):
    from resource_lifetime import inherited_fds
    return subprocess.run(['bash','-c',case.prelude+case.functions+'\n'+script],cwd=case.repo,
        env=dict(case.env,FIXTURE_NOW=str(now),FAULT=fault),pass_fds=inherited_fds(),capture_output=True,text=True)


def install_transport(scenario):
    """Extend the existing executable fixture with read-only inventory routes."""
    script = scenario.bin/'gh'
    script.write_text('#!/usr/bin/python3\nimport sys\nsys.path.insert(0,'+
                      repr(str(scenario._scenario_api.TREE))+')\n'+
                      'from sup.tests.task_close_fixture import github_main\ngithub_main()\n')
    script.chmod(0o755)
    scenario.env.update(E2E_CLOSE_TREE=str(scenario._scenario_api.TREE),
                        E2E_CLOSE_REPO=str(scenario.repo),
                        PILOT_PLAN=str(scenario.args.plan),
                        PILOT_EVIDENCE_TASKS=str(scenario.args.completions.parent),
                        OWNER_CHAIN_CHECKPOINT=str(scenario.args.chain.with_name(
                            'owner-answers.chain.tsv.checkpoint.json')))
    # The live Completion API binds its source context to the plan directory.
    agreement_root=scenario.args.plan.parent/'packet-agreements'
    shutil.copytree(scenario.producer.agreements,agreement_root,dirs_exist_ok=True)
    os.environ.update(scenario.env)


def github_main():
    """Only external REST bytes are supplied; all validators remain production."""
    args=sys.argv[1:]
    endpoint=next((x for x in args if x.startswith('repos/')),None)
    prefix='repos/'+REPOSITORY+'/'
    route=endpoint[len(prefix):] if endpoint and endpoint.startswith(prefix) else None
    data=json.loads(Path(os.environ['E2E_GITHUB_DB']).read_text())
    # Candidate83's executable fixture natively handles --body-file and emits
    # html_url from actual create. Forward the complete argv/body-file boundary.
    value=None;handled=False
    if args and args[0]=='api':
        if route=='branches/main':
            head=subprocess.check_output(['git','-C',os.environ['E2E_CLOSE_REPO'],
                                          'rev-parse','origin/main'],text=True).strip()
            value=dict(name='main',commit=dict(sha=head));handled=True
        elif route and route.startswith(('pulls?state=closed','pulls?state=all')):
            rows=[data['pr']] if data.get('created') else []
            if route.startswith('pulls?state=closed'):
                rows=[row for row in rows if row.get('state','').lower()=='closed']
            # This timestamp is external fixture metadata, not a completion row.
            value=[dict(row,updated_at=row.get('updated_at','2026-11-13T00:01:00Z'))
                   for row in rows];handled=True
    if not handled:
        runpy.run_path(str(Path(os.environ['E2E_CLOSE_TREE'])/'sup/tests/e2e/github.py'),
                       run_name='__main__')
        return
    with open(os.environ['E2E_GH_TRANSCRIPT'],'a') as log:
        log.write(json.dumps(args)+'\n')
    if '--slurp' in args:value=[value]
    if '--jq' in args:
        result=subprocess.run(['jq','-r',args[args.index('--jq')+1]],
                              input=json.dumps(value),text=True)
        raise SystemExit(result.returncode)
    print(json.dumps(value))


INITIAL_PYTHON = r'''import json,os,subprocess,sys
from pathlib import Path
sys.path.insert(0,REAL_SUP)
from resource_lifetime import inherited_fds
args=sys.argv[1:];root=Path(os.environ['TASK_CLOSE_INITIAL_ROOT'])
with (root/'initial-process-calls.jsonl').open('a') as stream:stream.write(json.dumps(args)+'\n')
is_create=len(args)>1 and Path(args[0]).name=='pr_lifecycle.py' and args[1]=='--create'
is_bind=len(args)>1 and Path(args[0]).name=='task_custody.py' and args[1]=='bind-locks'
if is_create and os.environ.get('FAULT')=='create':
    # Lose only the successful central CLI response. Actual creation, receipt
    # and fresh accounting run first and remain authoritative on retry.
    with (Path(os.environ['W'])/'actual-create-response').open('wb') as output:
        result=subprocess.run([REAL_PYTHON,*args],stdout=output,pass_fds=inherited_fds())
    raise SystemExit(result.returncode or 1)
if is_bind:
    result=subprocess.run([REAL_PYTHON,*args],pass_fds=inherited_fds())
    if result.returncode==0:(Path(os.environ['W'])/'locks-bound').write_text('actual bind completed\n')
    raise SystemExit(result.returncode)
os.execv(REAL_PYTHON,[REAL_PYTHON,*args])
'''


def install_initial_transport(root, environment):
    """External process/service adapters for the existing initial-resume tests.

    The child behind Task GO is an executable process, so the old shell-local
    gh/python3 seams cannot follow it. This adapter preserves those declared
    transport faults while running the real creation, custody and bind CLIs.
    """
    root=Path(root);binary=root/'task-close-initial-bin';binary.mkdir(exist_ok=True)
    python=binary/'python3'
    python.write_text('#!'+sys.executable+'\n'+INITIAL_PYTHON.replace('REAL_PYTHON',repr(sys.executable)).replace(
        'REAL_SUP',repr(str(Path(__file__).resolve().parents[1]))))
    python.chmod(0o755)
    gh=binary/'gh'
    gh.write_text('#!'+sys.executable+'\nimport sys\nsys.path.insert(0,'+repr(str(Path(__file__).resolve().parents[2]))+')\n'+
        'from sup.tests.task_close_fixture import initial_github_main\ninitial_github_main()\n')
    gh.chmod(0o755)
    return dict(environment,PATH=str(binary)+os.pathsep+environment['PATH'],
                TASK_CLOSE_INITIAL_ROOT=str(root),PILOT_EVIDENCE_TASKS=str(root/'initial-tasks'))


def initial_github_main():
    """Keep real typed creation transport; adapt only service metadata/effects."""
    args=sys.argv[1:];root=Path(os.environ['TASK_CLOSE_INITIAL_ROOT'])
    run=Path(os.environ['W']);config=json.loads((root/'provider-config.json').read_text())
    fault=os.environ.get('FAULT','none')
    def head():
        return subprocess.check_output(['git','-C',config['repo'],'rev-parse','HEAD'],text=True).strip()
    def emit(value):
        if '--slurp' in args:value=[value]
        if '--jq' in args:
            result=subprocess.run(['jq','-r',args[args.index('--jq')+1]],input=json.dumps(value),text=True)
            raise SystemExit(result.returncode)
        print(json.dumps(value));raise SystemExit(0)
    # The existing creation fixture owns the actual POST and exact pulls/7 GET.
    if args[:2]==['pr','create'] or args==['api','repos/'+REPOSITORY+'/pulls/7']:
        from sup.tests.repair_creation_fixture import GH
        exec(compile(GH,'<declared creation service fixture>','exec'),{'__name__':'__main__'})
        return
    with (root/'provider-calls.jsonl').open('a') as stream:stream.write(json.dumps(args)+'\n')
    if args[:2]==['pr','list']:
        if fault=='create' or not (run/'created').exists():emit([])
        emit([dict(url='https://github.com/'+REPOSITORY+'/pull/7')])
    if args[:2]==['pr','view']:
        body=run/'remote-body'
        emit(dict(number=7,headRefOid=head(),headRefName='codex/s1',baseRefName='main',
            state='CLOSED' if fault=='closed' else 'OPEN',
            body=body.read_text() if body.exists() else '(S1) existing remote prose'))
    if args[:2]==['pr','edit'] and '--body-file' in args:
        body=Path(args[args.index('--body-file')+1]).read_bytes();(run/'remote-body').write_bytes(body)
        with (run/'body-edits').open('a') as stream:stream.write('edited\n')
        return
    if args[:2]==['pr','comment'] and '--body-file' in args:
        (run/'comment').write_bytes(Path(args[args.index('--body-file')+1]).read_bytes())
        with (run/'comment-posts').open('a') as stream:stream.write('post\n')
        raise SystemExit(1 if fault=='comment' else 0)
    if args[:1]==['api'] and any('/issues/7/comments' in item for item in args):
        body=run/'comment';emit([dict(body=body.read_text())] if body.exists() else [])
    raise SystemExit('undeclared initial-publication service fixture route '+repr(args))


class CompletionRefusalFixture:
    """Existing offline evidence stand-ins; no positive acceptance assertions."""
    def setUp(self):
        from sup.tests import test_enforce_0c as existing
        from sup.tests.test_plan_enforcement import Base
        self.existing=existing
        self.core=existing.Core();self.core.setUp()
        self.chooser=Base();self.chooser.setUp()
        self.addCleanup(self.chooser.tearDown)
        self.state=self.chooser.state
        self.slice=existing.slice_('S1',kind='PR',status='TODO')
        self.next=existing.slice_('NEXT',kind='PR',order=2,status='TODO',
                                  depends_on=['S1'],depends_on_resolved=['S1'])
        self.plan=dict(version='v53',slices=[self.slice,self.next],
                       execution_policy=dict(completion_records=True))
        self.pr,self.record=self.core.pr_fixture(self.slice)

    def engine(self):
        from plan_completion import Completion
        return Completion(self.plan,[],self.core.p)

    def next_choice(self,engine):
        from sup.tests.test_plan_enforcement import PN
        env=self.chooser.env();env.completion=engine
        env.merged_titles=[(self.pr['number'],self.pr['title'])]
        return PN.evaluate(self.plan,[],env)
