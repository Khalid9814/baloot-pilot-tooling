"""Shared deterministic admission-to-merge policy. No GitHub mutation commands.

Optional master-plan.json is installed separately. Its absence leaves legacy
queue dispatch working. No absent plan ever authorizes a plan admission.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

SUP = Path(__file__).resolve().parent
TASKS = Path('/home/khalid/work/codex-tasks')
PILOT = SUP.parent
HEX = re.compile(r'[0-9a-f]{40}')


def run(argv):
    r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise ValueError('command failed: ' + str(argv[0]) + ': ' + r.stderr[:120])
    return r.stdout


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
                          capture_output=True, timeout=30).returncode == 0


def published_evidence(body, head, load):
    # The merge record is JSON, linked by the PR body and verified by hash.
    m = re.findall(r'^MERGE_RECORD: (\S+) ([0-9a-f]{64})$', body, re.M)
    if len(m) != 1:
        return False
    import hashlib
    raw = load(m[0][0])
    if hashlib.sha256(raw).hexdigest() != m[0][1]:
        return False
    r = json.loads(raw)
    decisions = r.get('decisions', [])
    return (r.get('head') == head and r.get('author_assessment',{}).get('complete') is True and
            bool(r.get('agreement')) and len(decisions) == 2 and
            {d.get('model') for d in decisions} == {'Claude','Codex'} and
            all(d.get('head') == head and d.get('verdict') == 'PASS' and d.get('published_url','').startswith('https://github.com/')
                for d in decisions))


def policy_gate(plan, state, pr, sid, started, done, exception=False):
    from plan_freeze import problem
    reason = problem(plan, sid, started, done, exception)
    if reason:
        raise ValueError(reason)


def candidate(repo, state, pr):
    import hashlib
    row = json.loads(run(['gh','api',f'repos/Khalid9814/baloot-platform/pulls/{pr}']))
    head = row['head']['sha']
    if row['state'] != 'open' or not HEX.fullmatch(head):
        raise ValueError('candidate is not open at a readable exact head')
    git(repo,'fetch','-q','origin','main',f'pull/{pr}/head:refs/remotes/pr/{pr}')
    if git(repo,'rev-parse',f'pr/{pr}').strip() != head:
        raise ValueError('candidate head changed during fetch')
    paths = git(repo,'diff','--no-ext-diff','--no-textconv','--name-only','origin/main...'+head).splitlines()
    if not paths or owner_merge(paths):
        raise ValueError('owner merges governance paths; candidate cannot occupy the slot')
    if any(p.startswith('.github/') for p in paths):
        diff = git(repo,'diff','--no-ext-diff','--no-textconv','--full-index','origin/main...'+head,'--','.github')
        if not github_approval(state,pr,head,hashlib.sha256(diff.encode()).hexdigest()):
            raise ValueError('current-head exact-diff owner approval missing')
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('command', choices=['candidate','merge','observe'])
    ap.add_argument('--pr', type=int)
    ap.add_argument('--repo', default='/home/khalid/work/baloot-platform')
    ap.add_argument('--state', default=str(PILOT/'baloot-state'))
    ap.add_argument('--plan', default=str(TASKS/'master-plan.json'))
    a = ap.parse_args()
    try:
        if a.command == 'candidate':
            candidate(a.repo,a.state,a.pr)
        elif Path(a.plan).exists():
            spec = importlib.util.spec_from_file_location('plan_next_merge',SUP/'plan-next.py')
            pn = importlib.util.module_from_spec(spec); spec.loader.exec_module(pn)
            plan = pn.load_plan(a.plan)
            # Reuse the chooser's complete evidence environment at the merge boundary.
            ns = argparse.Namespace(state=a.state,repo=a.repo,prs_json=None,merged_json=None,merged_since=None,
                                    plan_obj=plan,agreements=str(TASKS/'packet-agreements'))
            env = pn.real_env(ns)
            if not hasattr(env,'completion'):
                raise ValueError('completion verifier unavailable: no plan merge')
            if a.command == 'merge':
                sid = env.completion.identity_for(a.pr)
                policy_gate(plan,a.state,a.pr,sid,env.started,env.completion.done,env.completion.freeze_exception(a.pr))
            if a.command == 'merge' and not env.completion.merge_ready(a.pr):
                raise ValueError('current-head merge evidence incomplete')
            if a.command == 'observe':
                for pr in env.open_prs:
                    # Actual main graph movement, including merges outside the slot.
                    head = pr.get('headRefOid')
                    git(a.repo,'fetch','-q','origin',f'pull/{pr["number"]}/head:refs/remotes/pr/{pr["number"]}')
                rg = importlib.util.spec_from_file_location('regate_observe',SUP/'plan-regate-check.py')
                m = importlib.util.module_from_spec(rg); rg.loader.exec_module(m)
                m.all_open(a.repo,a.state,env.open_prs,a.state)
                from plan_observe import observe
                observe(plan,a.state,git(a.repo,'rev-parse','origin/main').strip(), env.completion.merged,
                        env.started,env.completion.done,
                        lambda old,new:git(a.repo,'rev-list',old+'..'+new).splitlines(),env.completion.identity_for)
        return 0
    except (ValueError,KeyError,TypeError,OSError,subprocess.SubprocessError) as exc:
        print('enforcement refused: '+str(exc),file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
