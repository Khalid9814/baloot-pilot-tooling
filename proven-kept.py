#!/usr/bin/env python3
"""Supervisor 2026-10-30 (root fix, #1712 merge dropped 5 proven bindings): every transition proven on the merge base must
stay proven with its proof bindings, unless this PR's delivery/evidence names it under "Reopened transitions" with a reason."""
import json, subprocess, sys
base = sys.argv[1]
P = 'contracts/state_machine_test_bindings.json'
def load(ref):
    r = subprocess.run(['git', 'show', f'{ref}:{P}'], capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 else None
old, new = load(base), None
try: new = json.load(open(P))
except Exception: sys.exit(0)
if not old: sys.exit(0)
key = lambda t: (t['machine_id'], t['from'], t['to'], t.get('trigger'))
nmap = {key(t): t for t in new.get('transitions', [])}
ev = '\n'.join(open(f, encoding='utf-8', errors='ignore').read() for f in subprocess.run(['git', 'diff', '--name-only', base, 'HEAD'], capture_output=True, text=True).stdout.split() if f.startswith('delivery/evidence/') and f.endswith('.md'))
bad = []
for t in old.get('transitions', []):
    if t.get('status') != 'proven': continue
    n = nmap.get(key(t))
    lost = n is None or n.get('status') != 'proven' or any(k for k, v in (t.get('proof') or {}).items() if v and not (n.get('proof') or {}).get(k))
    if lost and f"{t['machine_id']} {t['from']} -> {t['to']}" not in ev:
        bad.append(f"{t['machine_id']} {t['from']} -> {t['to']}")
if bad:
    print('Proven transitions on main lost their proven status or proof bindings (usually a bad merge resolution: take main\'s binding entry, then regenerate counts).')
    print('If reopening is intended, name each as "<machine> <from> -> <to>" with the reason in this PR\'s delivery/evidence under "Reopened transitions":')
    for b in bad: print('  -', b)
    sys.exit(1)
