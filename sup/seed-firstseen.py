# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, subprocess, os, datetime as dt
A = '/home/khalid/work/baloot-autopilot3'; S = A + '/baloot-state'
prs = subprocess.run(['gh', 'pr', 'list', '-R', 'Khalid9814/baloot-platform', '--state', 'open', '--label', 'autopilot:needs-fix',
                      '--json', 'number', '-q', '.[].number'], capture_output=True, text=True).stdout.split()
lines = []
for f in (A + '/baloot-log.txt', S + '/sknana-log.txt'):
    try: lines += open(f, errors='replace').read().splitlines()
    except OSError: pass
for n in prs:
    if os.path.exists(f'{S}/lastclaim-{n}') or os.path.exists(f'{S}/firstseen-{n}'):
        print(n, 'has stamp'); continue
    last = None
    for ln in lines:
        m = re.match(r'^(\S+Z) ', ln)
        if m and re.search(rf'PR #{n}\b|#{n}\b', ln):
            last = m.group(1)
    if last:
        t = int(dt.datetime.strptime(last, '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc).timestamp())
        open(f'{S}/firstseen-{n}', 'w').write(str(t))
        print(n, 'seeded from', last)
    else:
        print(n, 'no log activity; left unseeded')
