"""Real owner processes and inherited run locks; only external authority is adapted."""
from pathlib import Path
import shlex
import subprocess
from sup.tests import test_repair12_u4 as parent_fixture

SUP=Path(__file__).resolve().parents[1]


def parent(test):
    case=parent_fixture.InitialPublication();case.setUp();test.addCleanup(case.doCleanups)
    # Replace only the setup reservation with one actually owned by the first
    # publisher process. No dead PID or successful creation receipt is invented.
    case.job.unlink()
    (case.state/'task-leases/S1.json').unlink()
    (case.state/'task-leases/S1.md').unlink()
    return case


def prelude(case):
    value=case.prelude.replace('python3(){','fixture_python3(){')
    # The production Task transport must pass the new holder context too.
    transport=(SUP/'prep/packet-reservation.sh').read_text().split('task_release() {',1)[0]
    value+=case.functions+'\n'+transport
    value+='''
python3(){
  if [[ "$1" = */task_custody.py ]]; then
    command python3 -c "$(cat <<'RECOVERY_AUTHORITY'
import os,runpy,sys,time
from pathlib import Path
sys.argv=sys.argv[1:];sys.path.insert(0,str(Path(sys.argv[0]).parent))
time.time=lambda:float(os.environ['FIXTURE_NOW'])
if sys.argv[1]=='initial-next':
    import task_custody
    def authority(state,repo,row):
        # Only the external authority boundary is adapted. Task/current-process
        # checks, run locks, CAS, GET, claim, protocol and accounting are real.
        with (Path(state)/'authority-reads').open('a') as stream:stream.write(row['task_code']+'\\n')
        locks=Path(state)/'fixture-plan-locks';locks.mkdir(exist_ok=True)
        (locks/'authority-prepared').write_text(row['task_code'])
    print(task_custody.initial_next(sys.argv[2],sys.argv[3],authority=authority,recovery_pid=int(os.environ["TASK_RECOVERY_PID"])))
else:runpy.run_path(sys.argv[0],run_name='__main__')
RECOVERY_AUTHORITY
)" "$@"
  else fixture_python3 "$@"; fi
}
'''
    return value+'\nsource '+shlex.quote(str(SUP/'resource-lifetime.sh'))+'\n'


def first_script(case, *, hold=False, orphan=False):
    values='\n'.join(k+'='+shlex.quote(v) for k,v in case.values.items() if k!='TASK_LEASE_RECORD')
    script=prelude(case)+values+'''
resource_lease "$W" || exit 91
TASK_LEASE_RECORD=$(task_lease reserve khalidWorks "$$" < .autopilot/task-packet.md) || exit 92
_generation=$(printf '%s' "$TASK_LEASE_RECORD" | command python3 -c 'import json,sys;print(json.load(sys.stdin)["generation"])')
task_lease update S1 "$_generation" "{\\"phase\\":\\"branching\\",\\"run\\":\\"$W\\",\\"branch\\":\\"codex/s1\\"}" >/dev/null || exit 93
export W SLOT PLAN_NEXT TASK_BASE_BRANCH TASK_WORK_BRANCH TASK_LEASE_RECORD TASK_START_HEAD
INITIAL_JOB=$(task_lease initial-save) || exit 94
initial_publish
_rc=$?
printf '%s\\n' "$$" > "$W/first-owner.pid"
printf '%s\\n' "$_rc" > "$W/first-result"
'''
    if orphan:
        script+='''bash -c 'echo ready > "$1/child-ready"; while [ ! -e "$1/release-child" ]; do command sleep 0.02; done' child "$W" >/dev/null 2>&1 &
echo $! > "$W/child.pid"
while [ ! -e "$W/child-ready" ]; do command sleep 0.02; done
'''
    if hold:script+='while [ ! -e "$W/release-first-owner" ]; do command sleep 0.02; done\n'
    return script+'exit "$_rc"\n'


def start(case, *, hold=False, orphan=False, fault='get-down'):
    env=dict(case.env,FIXTURE_NOW='1000',FAULT='none',CREATION_FIXTURE_FAULT=fault)
    return subprocess.Popen(['bash','-c',first_script(case,hold=hold,orphan=orphan)],cwd=case.repo,env=env,
                            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)


def finish(test,process):
    out,err=process.communicate(timeout=40)
    test.assertNotEqual(process.returncode,0,out+err)
    return out,err


def recover(case, *, now=1061):
    script=prelude(case)+'''
SLOT=1;fixpr="";adopt="";release_pr(){ :; }
'''+(SUP/'prep/recover-publication.sh').read_text()+'\necho no-recoverable-job\n'
    env=dict(case.env,FIXTURE_NOW=str(now),FAULT='none')
    env.pop('CREATION_FIXTURE_FAULT',None)
    return subprocess.run(['bash','-c',script],cwd=case.repo,env=env,capture_output=True,text=True,timeout=45)


def intent(case):
    paths=list((case.state/'pr-creations').glob('*.json'))
    if len(paths)!=1:raise AssertionError(paths)
    return paths[0]


def posts(case):
    from sup.tests import repair_creation_fixture
    return [r for r in repair_creation_fixture.calls(case.root) if r[:2]==['pr','create']]
