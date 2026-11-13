#!/usr/bin/env python3
"""plan-regate-check.py - master-plan enforcement cases (d) and (e) for the merge slot (deterministic).

  plan-regate-check.py PR [--head SHA] [--evidence-sha SHA] [--repo DIR] [--state DIR]
      Case e. Reference = the origin/main sha of the newest gatepass-<PR>-<HEAD>-<MAIN> marker for the
      CURRENT head (mergegate.sh writes it when the local gate passed), else merge-base(origin/main, HEAD).
      If any path in the PR diff (merge-base..HEAD, renames split) changed on origin/main since the
      reference -> REGATE (exit 10): merge origin/main into the PR, re-run the local task gate on the new
      head, wait for required GitHub checks AND a fresh independent review on that exact new head.
      Else, if --evidence-sha (head the review/CI evidence was obtained on) differs from HEAD ->
      FRESH_EVIDENCE_REQUIRED (exit 11): older-head evidence never counts.
      Else OK (exit 0). Any unreadable input -> ERROR (exit 2); callers treat 2 as REGATE (fail closed).
  plan-regate-check.py --all-open [--prs-json FILE] [--mark-dir DIR]
      Case d (out-of-slot merge): after main moved by ANY route, every open PR whose diff touches a path
      changed on main since its reference is listed (and, with --mark-dir, gets regate-<PR> written there).
      A PR whose head is not in the local clone is listed as UNKNOWN (fail closed). Exit 10 if any listed.
  plan-regate-check.py --slot PR [--state DIR]
      Case d (single merge slot): exit 0 when baloot-state/current is empty or holds PR, 12 when it holds
      another PR (the caller must not take the slot), 2 when unreadable.
The repo is never fetched here: the caller (merge slot clone) fetches origin/main and the PR head first.
gh is used at most once (REST pulls/N for the head sha, or one pr list for --all-open), as the binary.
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
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

REPO = 'Khalid9814/baloot-platform'
STATE = Path('/home/khalid/work/baloot-autopilot3/baloot-state')
HEX40 = re.compile(r'[0-9a-f]{40}')


class Fatal(Exception):
    pass


def git(repo, *args, check=True):
    r = subprocess.run([sys.executable, str(Path(__file__).with_name('pilot_git.py')), '-C', str(repo), *args], capture_output=True, text=True, timeout=120)
    if check and r.returncode != 0:
        raise Fatal(f'git {" ".join(args[:3])}: {r.stderr.strip()[:200]}')
    return r


def gh(state, args):
    try:
        with open(Path(state) / 'gh-calls.log', 'a') as fh:
            fh.write(f'{int(time.time())} {os.environ.get("BALOOT_HOST", "khalidWorks")} {os.environ.get("GH_ROLE", "?")}/plan-regate {args[0]} {args[1]}\n')
    except OSError:
        pass
    r = subprocess.run(['gh', *args], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise Fatal(f'gh {" ".join(args[:2])}: {r.stderr.strip()[:200]}')
    return r.stdout


def names(repo, a, b):
    out = git(repo, 'diff', '--name-only', '--no-renames', a, b).stdout
    return {l for l in out.splitlines() if l}


def reference(repo, state, pr, head, main):
    """(ref_sha, source): newest gatepass main sha for this exact head that is on main, else merge-base."""
    best, best_n = None, None
    for f in Path(state).glob(f'gatepass-{pr}-{head}-*'):
        m = f.name.rsplit('-', 1)[1]
        if not HEX40.fullmatch(m) or git(repo, 'merge-base', '--is-ancestor', m, main, check=False).returncode != 0:
            continue
        n = int(git(repo, 'rev-list', '--count', f'{m}..{main}').stdout.strip())
        if best_n is None or n < best_n:
            best, best_n = m, n
    if best:
        return best, 'gatepass'
    return git(repo, 'merge-base', main, head).stdout.strip(), 'merge-base'


def check(repo, state, pr, head, evidence_sha=None, main_ref='origin/main'):
    if not HEX40.fullmatch(head or ''):
        raise Fatal(f'head sha {head!r} is not a 40-hex sha')
    if git(repo, 'cat-file', '-e', f'{head}^{{commit}}', check=False).returncode != 0:
        raise Fatal(f'head {head[:8]} is not in {repo} (fetch the PR head first)')
    main = git(repo, 'rev-parse', main_ref).stdout.strip()
    ref, src = reference(repo, state, pr, head, main)
    if git(repo, 'merge-base', '--is-ancestor', ref, main, check=False).returncode != 0:
        raise Fatal(f'reference {ref[:8]} is not on {main_ref}')
    mb = git(repo, 'merge-base', main, head).stdout.strip()
    pr_paths = names(repo, mb, head)
    main_paths = names(repo, ref, main) if ref != main else set()
    overlap = sorted(pr_paths & main_paths)
    out = dict(pr=pr, head=head, main=main, reference=ref, reference_source=src, pr_paths=len(pr_paths),
               main_changed_paths=len(main_paths), overlap=overlap,
               head_is_evidence_head=(evidence_sha == head) if evidence_sha else None)
    if overlap:
        out.update(verdict='REGATE', action='merge origin/main into the PR, re-run the local task gate on the new head, '
                   'wait for required GitHub checks and a fresh independent review on that exact new head; '
                   'evidence from older heads never counts')
        return out, 10
    if evidence_sha and evidence_sha != head:
        out.update(verdict='FRESH_EVIDENCE_REQUIRED', action=f'evidence is for {evidence_sha[:8]}, head is {head[:8]}: '
                   'obtain a fresh review receipt and successful required CI on the exact head before merge')
        return out, 11
    out.update(verdict='OK', action='no PR path changed on main since the reference; merge_gate still requires '
               'fresh review + required CI on this exact head')
    return out, 0


def all_open(repo, state, prs, mark_dir=None, main_ref='origin/main'):
    listed = []
    for pr in prs:
        n, head = int(pr['number']), pr.get('headRefOid', '')
        try:
            res, rc = check(repo, state, n, head, main_ref=main_ref)
        except Fatal as exc:
            listed.append(dict(pr=n, verdict='UNKNOWN', reason=str(exc)))
            continue
        if rc == 10:
            listed.append(dict(pr=n, verdict='REGATE', head=head, overlap=res['overlap']))
    if mark_dir:
        Path(mark_dir).mkdir(parents=True, exist_ok=True)
        for x in listed:
            (Path(mark_dir) / f'regate-{x["pr"]}').write_text(json.dumps(x) + '\n')
    return listed


def slot(state, pr):
    f = Path(state) / 'current'
    if not f.exists() or not f.read_text().strip():
        return 0, 'slot free'
    cur = f.read_text().split()[0]
    if not cur.isdigit():
        raise Fatal(f'unreadable merge slot {f}')
    return (0, f'slot held by #{cur} (this PR)') if int(cur) == pr else (12, f'slot held by #{cur}: one PR at a time')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('pr', nargs='?', type=int)
    ap.add_argument('--repo', default='.')
    ap.add_argument('--state', default=str(STATE))
    ap.add_argument('--head')
    ap.add_argument('--evidence-sha')
    ap.add_argument('--main-ref', default='origin/main')
    ap.add_argument('--all-open', action='store_true')
    ap.add_argument('--prs-json')
    ap.add_argument('--mark-dir')
    ap.add_argument('--slot', type=int)
    a = ap.parse_args(argv)
    try:
        if a.slot is not None:
            rc, msg = slot(a.state, a.slot)
            print(json.dumps(dict(slot=a.slot, result=msg)))
            return rc
        if a.all_open:
            prs = json.loads(Path(a.prs_json).read_text()) if a.prs_json else json.loads(gh(a.state, [
                'pr', 'list', '-R', REPO, '--state', 'open', '--limit', '200', '--json', 'number,headRefOid']))
            if len(prs) >= 200:
                raise Fatal('200+ open PRs: list may be truncated')
            listed = all_open(a.repo, a.state, prs, a.mark_dir, a.main_ref)
            print(json.dumps(dict(result='REGATE_NEEDED' if listed else 'NONE', prs=listed), indent=1))
            return 10 if listed else 0
        if a.pr is None:
            raise Fatal('PR number required')
        head = a.head or gh(a.state, ['api', f'repos/{REPO}/pulls/{a.pr}', '--jq', '.head.sha']).strip()
        out, rc = check(a.repo, a.state, a.pr, head, a.evidence_sha, a.main_ref)
        print(json.dumps(out, indent=1))
        return rc
    except (Fatal, ValueError, OSError, KeyError, TypeError, IndexError, AttributeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps(dict(result='ERROR', verdict='REGATE', reason=f'{exc} (fail closed: treat as REGATE)')))
        return 2


if __name__ == '__main__':
    sys.exit(main())
