"""Shared deterministic admission-to-merge policy. No GitHub mutation commands.

The master plan is installed separately. Independent merge gates always run.
Missing plan policy is loud, and loss after installation refuses all merges.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

SUP = Path(__file__).resolve().parent
TASKS = Path('/home/khalid/work/codex-tasks')
PILOT = SUP.parent
HEX = re.compile(r'[0-9a-f]{40}')
BLOCKING_LABELS = frozenset({'autopilot:hold', 'autopilot:needs-fix',
                             'autopilot:preparing', 'autopilot:escalated'})


def run(argv):
    r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise ValueError('command failed: ' + str(argv[0]) + ': ' + r.stderr[:120])
    return r.stdout


def regate(repo, log, devtools=TASKS/'devtools'):
    """Try existing host slots once; bound execution and retain this run's output.

    Exit 75 is non-counting infrastructure/capacity, never permission to merge.
    The canonical runner supplies temporary directories and process cleanup.
    """
    import fcntl
    import time
    devtools=Path(devtools);log=Path(log)
    with log.open('w') as output:
        output.write('### merge-slot local gate --base origin/main\n');output.flush()
        handle=None; heavy=None
        try:
            # gate.sh and main-baseline.sh share this host-wide capacity authority.
            lock_root=Path(os.environ.get('PILOT_TEST_ROOT',str(PILOT)))
            count=int(os.environ.get('BALOOT_HEAVY_LOCKS','1'))
            if count<1:raise ValueError('invalid heavy gate capacity')
            for name in (['.gate.lock','.gate.lock.2'] if count>=2 else ['.gate.lock']):
                f=(lock_root/name).open('a')
                try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:f.close();continue
                heavy=f;break
            if heavy is None:
                output.write('INFRA: pilot heavy gate capacity busy; retry another merge tick\n')
                return 75
            spec=importlib.util.spec_from_file_location('merge_gate_slots',devtools/'gate_slots.py')
            slots=importlib.util.module_from_spec(spec);spec.loader.exec_module(slots)
            if slots.SLOTS<1:raise ValueError('invalid host gate capacity')
            slots.LOCK_DIR.mkdir(parents=True,exist_ok=True)
            # Same locks as gate_slots.acquire, with no polling under the merge lock.
            for index in range(slots.SLOTS):
                f=(slots.LOCK_DIR/f'slot-{index}.lock').open('a')
                try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
                except BlockingIOError:f.close();continue
                handle=f;break
            if handle is None:
                output.write('INFRA: host gate capacity busy; retry another merge tick\n')
                return 75
            env=os.environ.copy();env['GATE_SLOT_HELD']='1'
            started=time.monotonic()
            try:
                result=subprocess.run(['timeout','--kill-after=30','2400',sys.executable,
                    str(devtools/'gate_slot_run.py'),'--',sys.executable,str(devtools/'gate.py'),
                    str(repo),'--base','origin/main'],env=env,stdout=output,stderr=subprocess.STDOUT,timeout=2435)
                rc=result.returncode
            except subprocess.TimeoutExpired:
                rc=124
            output.write(f'\n### exit {rc}; took {time.monotonic()-started:.1f}s\n');output.flush()
            text=log.read_text(errors='replace')
            # Reuse gate-summary's timeout format. Explicit startup failures are
            # infrastructure too; an assertion/type/test failure remains a repair.
            startup_pattern=r'command not found|No such file or directory|Cannot find (?:module|package)|ModuleNotFoundError'
            startup=re.search(startup_pattern,text)
            defect=re.search(r'AssertionError|not ok [0-9]|error TS[0-9]|FAIL(?:ED)?:? (?:test|assert)',text,re.I)
            # gate.py publishes each completed lane before starting the next one.
            failed_lanes=re.finditer(r'(?ms)(.*?)^EXIT CODE: (-?\d+) \|[^\n]*(?:\n|$)',text)
            defect=defect or any(int(lane[2]) not in (0,124,137,126,127) and
                                    not re.search(startup_pattern,lane[1]) for lane in failed_lanes)
            if not defect and (rc in (124,137,126,127) or (rc and startup)):
                output.write('### TIMEOUT/INFRA: bounded gate or dependency startup failed\n### FAILED: merge-slot gate\n')
                return 75
            if rc:output.write('### FAILED: merge-slot gate\n')
            return 0 if rc==0 else 1
        except (OSError,ValueError,ImportError) as exc:
            output.write(f'INFRA: gate runner unavailable: {exc}\n');return 75
        finally:
            if handle is not None:handle.close()
            if heavy is not None:heavy.close()


def git(repo, *args):
    return run(['git','-c','core.hooksPath=/dev/null','-c','diff.external=', '-C',repo,*args])


def owner_merge(paths):
    return any(p in ('AGENTS.md','CLAUDE.md','docs/agents','.codex','docs/rules','production/secrets') or
               p.startswith(('docs/agents/','.codex/','docs/rules/','production/secrets/')) for p in paths)


def github_approval(state, pr, head, diff):
    p = Path(state) / f'owner-approved-github-{pr}'
    if not p.is_file() or p.is_symlink():
        return False
    fields = p.read_text().split()
    if (len(fields) != 3 or fields[0] != diff or fields[2] != head or
            not fields[1].startswith('ledger:') or 'REBASED_FROM' in p.read_text()):
        return False
    return subprocess.run(['bash',str(SUP/'ledger-approval-check.sh'),str(pr),head,diff,fields[1][7:]],
                          env=dict(os.environ,OWNER_APPROVAL_STATE=str(state)),
                          capture_output=True, timeout=30).returncode == 0


def published_document(ref,load):
    from plan_records import sha
    raw=load(ref['published_url'])
    if sha(raw)!=ref.get('published_sha256'):raise ValueError('published evidence hash differs')
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('published evidence is not an object')
    return value


def merge_document(body,head,load,published=None):
    from plan_records import sha
    refs=re.findall(r'^MERGE_RECORD: (\S+) ([0-9a-f]{64})$',body,re.M)
    if len(refs)!=1:raise ValueError('one merge record required')
    raw=load(refs[0][0])
    if sha(raw)!=refs[0][1]:raise ValueError('merge record hash differs')
    r=json.loads(raw);decisions=r.get('decisions',[])
    if (r.get('head')!=head or r.get('author_assessment',{}).get('complete') is not True or
        not r.get('agreement') or len(decisions)!=2):raise ValueError('merge assessment/agreement/decisions incomplete')
    published=published or (lambda ref:published_document(ref,load))
    people=[]
    for ref in decisions:
        d=published(ref)
        if d.get('head')!=head or d.get('verdict')!='PASS' or d.get('model')!=ref.get('model'):
            raise ValueError('published decision head/model/verdict differs')
        people.append(d.get('model'))
    if set(people)!={'Claude','Codex'}:raise ValueError('both agents must publish decisions')
    review=published(r['independent_review'])
    if review.get('head')!=head:raise ValueError('published independent review is stale')
    r['independent_review']=review
    return r


def published_evidence(body,head,load,published=None):
    try:merge_document(body,head,load,published);return True
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError):return False


def policy_gate(plan, state, pr, sid, started, done, exception=False, round3_failed=False):
    from plan_freeze import problem
    reason = problem(plan, sid, started, done, exception, round3_failed=round3_failed)
    if reason:
        raise ValueError(reason)


def candidate(repo, state, pr):
    from pr_lifecycle import transact
    transact(state,pr,'check')
    import hashlib
    row = json.loads(run(['gh','api',f'repos/Khalid9814/baloot-platform/pulls/{pr}']))
    head = row['head']['sha']
    if row['state'] != 'open' or not HEX.fullmatch(head):
        raise ValueError('candidate is not open at a readable exact head')
    expected='Khalid9814/baloot-platform'
    if (row.get('number')!=pr or row.get('base',{}).get('ref')!='main' or
        (row.get('base',{}).get('repo') or {}).get('full_name')!=expected or
        (row.get('head',{}).get('repo') or {}).get('full_name')!=expected or
        not isinstance(row['head'].get('ref'),str) or not row['head']['ref']):
        raise ValueError('candidate repository/base/head differs from canonical task target')
    origin=git(repo,'remote','get-url','origin').strip()
    if origin not in {f'https://github.com/{expected}',f'https://github.com/{expected}.git',
                      f'git@github.com:{expected}.git',f'ssh://git@github.com/{expected}.git'}:
        raise ValueError('candidate origin is not the canonical repository')
    git(repo,'fetch','-q','origin','main',f'pull/{pr}/head:refs/remotes/pr/{pr}')
    if git(repo,'rev-parse',f'pr/{pr}').strip() != head:
        raise ValueError('candidate head changed during fetch')
    paths = git(repo,'diff','--no-ext-diff','--no-textconv','--name-only','origin/main...'+head).splitlines()
    if '(CI-READY-2-P1B3B)' in row.get('title',''):
        from merge_slot import ruleset_execution
        execution=ruleset_execution(state,repo)
        if not execution or execution.get('pr')!=pr or execution.get('head')!=head:
            raise ValueError('B3B needs verified ruleset execution for this exact head')
    if not paths or owner_merge(paths):
        raise ValueError('owner merges governance paths; candidate cannot occupy the slot')
    if any(p.startswith('.github/') for p in paths):
        diff = git(repo,'diff','--no-ext-diff','--no-textconv','--full-index','origin/main...'+head,'--','.github')
        if not github_approval(state,pr,head,hashlib.sha256(diff.encode()).hexdigest()):
            raise ValueError('current-head exact-diff owner approval missing')
    return row


def plan_environment(a,plan,pn=None):
    if pn is None:
        spec=importlib.util.spec_from_file_location('plan_next_merge',SUP/'plan-next.py')
        pn=importlib.util.module_from_spec(spec);spec.loader.exec_module(pn)
    plan=pn.load_plan(a.plan)
    problems=pn.executable_problems(plan,getattr(a,'receipt',pn.DEF['receipt']))
    if problems:raise ValueError('installed plan is not executable: '+'; '.join(problems))
    ns=argparse.Namespace(state=a.state,repo=a.repo,prs_json=None,merged_json=None,merged_since=None,
        plan_obj=plan,agreements=str(TASKS/'packet-agreements'),plan=a.plan,completions=str(TASKS/'plan-completions.tsv'))
    return pn.real_env(ns)


def effective_policy_plan(env):
    plan=getattr(env,'effective_plan',env.completion.plan)
    if plan is not env.completion.plan:raise ValueError('policy/completion effective plan differs')
    return plan


def main(argv=None):
    ap=argparse.ArgumentParser()
    ap.add_argument('command',choices=['candidate','merge','observe','regate'])
    ap.add_argument('--pr',type=int)
    ap.add_argument('--log',help='current regate invocation output')
    ap.add_argument('--require-completion',action='store_true',help='force real completion even during staged landing')
    ap.add_argument('--probe-evidence',action='store_true',help='producer/writer GET-only overlay, followed by real merge completion')
    ap.add_argument('--repo',default='/home/khalid/work/baloot-platform')
    ap.add_argument('--state',default=str(PILOT/'baloot-state'))
    ap.add_argument('--plan',default=os.environ.get('PILOT_PLAN',str(TASKS/'master-plan.json')))
    a=ap.parse_args(argv)
    if a.command=='regate':
        if not a.log:ap.error('regate requires --log')
        return regate(a.repo,a.log)
    from plan_errors import Fatal
    try:
        if a.probe_evidence:
            if a.command!='merge':raise ValueError('probe-evidence requires merge')
            from merge_probe import preflight
            from merge_record import api
            head=api(f'pulls/{a.pr}')['head']['sha']
            preflight(a.state,a.pr,head,a.repo,a.plan,True)
            return 0
        if a.command=='candidate':
            candidate(a.repo,a.state,a.pr);return 0
        from enforce_plan import load
        import merge_independent
        try:plan=load(a.plan,a.state)
        except (OSError,ValueError):
            if a.command=='observe':merge_independent.observe(a.repo,a.state)
            raise
        if a.command=='observe':merge_independent.observe(a.repo,a.state)
        if plan is None:
            if a.command=='merge':merge_independent.merge(a.repo,a.state,a.pr,a.require_completion)
            return 0
        env=plan_environment(a,plan)
        if not hasattr(env,'completion'):raise ValueError('completion verifier unavailable')
        # The environment reloaded and authenticated the source. Policy and
        # completion must use that same effective plan, even across replacement.
        plan=effective_policy_plan(env)
        if a.command=='merge':
            from health_parts.merge_mode import effective_enforcement_mode
            mode=effective_enforcement_mode(a.state,plan='installed',require_completion=a.require_completion)
            if mode['refused'] or not mode['required']:raise ValueError('installed completion policy unavailable')
            candidate(a.repo,a.state,a.pr)
            sid=env.completion.identity_for(a.pr)
            policy_gate(plan,a.state,a.pr,sid,env.started,env.completion.done,
                        env.completion.freeze_exception(a.pr),env.round3_failed)
            if not env.completion.merge_ready(a.pr):raise ValueError('current-head merge evidence incomplete: '+json.dumps(env.completion.problems,sort_keys=True))
        else:
            from plan_observe import observe
            observe(plan,a.state,git(a.repo,'rev-parse','origin/main').strip(),env.completion.merged,
                    env.started,env.completion.done,
                    lambda old,new:git(a.repo,'rev-list',old+'..'+new).splitlines(),env.completion.identity_for)
        return 0
    except (Fatal,ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as exc:
        print('enforcement refused: '+str(exc),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
