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
