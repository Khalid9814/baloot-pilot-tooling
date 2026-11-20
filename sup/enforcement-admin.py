#!/usr/bin/env python3
"""Supervisor-only lifecycle operations. Unsigned supervisor identity is OWNER_DEFERRED."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import fcntl
import json
from pathlib import Path
import re
import sys
import time
from merge_enforcement import git
import owner_record


def apply(command,state,repo,reason,main=None,plan=None):
    state=Path(state);state.mkdir(parents=True,exist_ok=True)
    with (state.parent/'.baloot.lock').open('a') as lock:
        # Administrative operations must be retried when the slot is busy.
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('slot busy; retry supervisor command after tick')
        if not reason.strip():raise ValueError('supervisor reason required')
        if command=='uninstall-plan':
            if Path(plan).exists():raise ValueError('move installed plan away before intentional uninstall')
            (state/'enforcement-plan-installed').unlink(missing_ok=True)
            (state/'enforcement-plan-alert.json').write_text(json.dumps(dict(severity='WARN',
                reason='UNINSTALLED_PLAN: supervisor intentional uninstall; plan-dependent gates unavailable'))+'\n')
        else:
            if not re.fullmatch('[0-9a-f]{40}',main or ''):raise ValueError('exact acknowledged main required')
            if git(repo,'rev-parse','origin/main').strip()!=main:raise ValueError('acknowledgement differs from fetched origin/main')
            # Keep an audit trail before clearing an alarm. A later movement is
            # still observed against this acknowledged main.
            alert=state/'enforcement-outside-merges.json'
            data=json.loads(alert.read_text()) if alert.exists() else None
            if data and data['main']!=main:raise ValueError('fetch/observe current main before acknowledging')
            with (state/'enforcement-outside-ack.jsonl').open('a') as out:
                out.write(json.dumps(dict(main=main,reason=reason,previous=data,at=time.time()))+'\n')
            owner_record.atomic(state/'enforcement-observe-installed', (main+'\n').encode())
            owner_record.atomic(state/'merge-observed-main', (main+'\n').encode())
            alert.unlink(missing_ok=True)
        with (state/'enforcement-admin.jsonl').open('a') as out:
            out.write(json.dumps(dict(command=command,reason=reason,at=time.time()))+'\n')


def main_cli():
    ap=argparse.ArgumentParser();ap.add_argument('command',choices=['uninstall-plan','ack-owner-merge'])
    ap.add_argument('--state',required=True);ap.add_argument('--repo',required=True);ap.add_argument('--reason',required=True)
    ap.add_argument('--main');ap.add_argument('--plan')
    a=ap.parse_args()
    try:
        if a.command=='uninstall-plan' and not a.plan:raise ValueError('--plan required')
        apply(a.command,a.state,a.repo,a.reason,a.main,a.plan);return 0
    except (OSError,ValueError,KeyError,TypeError) as e:
        print('supervisor lifecycle refused: '+str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main_cli())
