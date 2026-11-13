# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import time
S = '/home/khalid/work/baloot-autopilot3/baloot-state/'
for n in ('1659', '1679', '1672'):
    p = S + f'evidence-{n}.md'
    body = open(p).read()
    if 'gate_slot_run.py' not in body or body.startswith('# Why PR #' + n + ' left the queue (checks-infra'):
        continue
    hdr = (f'# Why PR #{n} left the queue (checks-infra: the gate tool gate_slot_run.py was missing on sknana, NOT a code failure, '
           f'{time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})\n'
           'Supervisor (lesson 60): the local gate could not start on sknana; make NO code change for this. The gate simply runs again.\n\n')
    open(p, 'w').write(hdr + body)
    fc = S + f'fixcount-{n}'
    try:
        c = int(open(fc).read().strip() or 0)
    except (OSError, ValueError):
        c = 0
    if n != '1672':
        open(fc, 'w').write(f'{max(0, c - 1)}\n')
    print(n, 'evidence relabelled; fixcount', c, '->', max(0, c - 1) if n != '1672' else c)
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T21:03Z lesson 60 fallout: evidence of #1659/#1679/#1672 (sknana rounds, gate tool missing) relabelled checks-infra; #1659/#1679 fixcount -1.\n')
