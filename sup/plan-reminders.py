#!/usr/bin/env python3
"""Deliver the blocked-lock outbox to #1527 and the supervisor; never release locks."""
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
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from merge_enforcement import SUP,run
from merge_slot import REPO,pages
from pr_lifecycle import save
from watchdog_parts.notification_delivery import read as read_regular


def needs_post(done,token):
    if done.get('token')!=token:return True
    if done.get('delivery_status')=='delivered':return False
    if done.get('url') and 'delivery_status' not in done:
        done['delivery_status']='delivered'
        return False
    return True


def deliver(locks,state):
    root=Path(locks);state=Path(state);state.mkdir(parents=True,exist_ok=True)
    if not root.exists():return 0
    with (root/'.reminders.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        active=[]
        for path in sorted(root.glob('*.reminder')):
            reminder_raw=read_regular(path)
            r=json.loads(reminder_raw);holder=r['holder'];record=path.with_suffix('.json')
            # Resolved or superseded locks must not publish stale escalations.
            if not os.path.lexists(record) or json.loads(read_regular(record))!=holder:continue
            frozen=', '.join(r['frozen_slices']) or '(none declared)'
            body=(f"Blocked lock >24h: {holder['slice_id']} PR #{holder['pr']}; path {r['frozen_path']}. "
                  f"Frozen slices: {frozen}. Supervisor: resolve blocker or record explicit supersession; lock stays held.")
            active.append(body)
            token='PILOT-LOCK-REMINDER:'+hashlib.sha256(reminder_raw).hexdigest()
            receipt=path.with_suffix('.published')
            done=json.loads(read_regular(receipt)) if os.path.lexists(receipt) else {}
            if done.get('token')==token and done.get('woken'):continue
            if needs_post(done,token):
                try:
                    comments=pages('issues/1527/comments?per_page=100')
                    comment=next((c for c in comments if token in c.get('body','')),None)
                    if comment is None:
                        done=dict(done,token=token,delivery_status='queued',woken=False)
                        save(receipt,json.dumps(done)+'\n',text=True,durable=True)
                        with tempfile.TemporaryDirectory(prefix='lock-reminder-') as d:
                            text=Path(d)/'body.md';text.write_text(body+'\n\n'+token+'\n')
                            url=run(['gh','issue','comment','1527','-R',REPO,'--body-file',text]).strip()
                    else:url=comment['html_url']
                    done=dict(token=token,url=url,woken=False,delivery_status='delivered')
                    save(receipt,json.dumps(done)+'\n',text=True,durable=True)
                except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError):
                    failed=dict(done,token=token,woken=False,delivery_status='failed')
                    try:
                        save(receipt,json.dumps(failed)+'\n',text=True,durable=True)
                    except OSError:
                        pass
                    raise
            elif done.get('delivery_status')=='delivered':
                save(receipt,json.dumps(done)+'\n',text=True,durable=True)
            # Wake is separately retried if posting succeeded but scheduling failed.
            subprocess.run(['systemd-run','--user','--collect','--quiet','/usr/bin/python3','-B',
                            '/home/khalid/work/baloot-autopilot3/sup/run-landed.py','sup/wake-supervisor.sh',
                            token.replace(':','-'),body+' Posted: '+done['url']],check=True,capture_output=True,timeout=30)
            done['woken']=True
            save(receipt,json.dumps(done)+'\n',text=True,durable=True)
        alert=state/'enforcement-lock-alert.json'
        if active:alert.write_text(json.dumps(dict(blocked=active))+'\n')
        else:alert.unlink(missing_ok=True)
    return 0


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--locks',default='/home/khalid/work/codex-tasks/locks')
    ap.add_argument('--state',default=str(SUP.parent/'baloot-state'))
    a=ap.parse_args()
    try:return deliver(a.locks,a.state)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:
        Path(a.state).mkdir(parents=True,exist_ok=True)
        (Path(a.state)/'enforcement-lock-alert.json').write_text('Blocked-lock reminder delivery failed; retry next watchdog tick: '+str(e)+'\n')
        print('lock reminder refused: '+str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
