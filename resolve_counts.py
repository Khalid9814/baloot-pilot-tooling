#!/usr/bin/env python3
"""Supervisor 2026-10-29 (root fix): auto-resolve merge conflicts in shared machine-proof registries.

For each given file with conflict markers, every conflict block must be one of:
  * number-only: both sides identical once digit runs are masked -> keep OUR side (counts are regenerated later);
  * the shared GAP-P0-MACHINES-S1 row (PLAN-REMAINING row 7 / its JSON scope carrying MACHINE_PROOF_COUNTS markers):
    every proof PR rewrote that shared narrative, so it conflicted on every merge (#1742 x3). Take MAIN's (their) side;
    a PR's own narrative belongs in its evidence file, and the count generator recomputes the numbers.
Otherwise the file is left untouched (UNRESOLVED) for a human/Codex resolution.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, sys
BLOCK = re.compile(r'^<<<<<<< [^\n]*\n(.*?)^=======\n(.*?)^>>>>>>> [^\n]*\n', re.S | re.M)
mask = lambda s: re.sub(r'\d+', '#', s)
def row7(side):
    lines = [l for l in side.splitlines() if l.strip()]
    if not lines:
        return False
    md = all(l.startswith('| 7 | GAP-P0-MACHINES-S1 |') for l in lines)
    js = 'MACHINE_PROOF_COUNTS_' in side and len(lines) <= 3
    return md or js
for path in sys.argv[1:]:
    try:
        text = open(path, encoding='utf-8').read()
    except OSError:
        print('UNRESOLVED', path); continue
    blocks = BLOCK.findall(text)
    if not blocks or '<<<<<<<' in BLOCK.sub('', text):
        print('UNRESOLVED', path); continue
    kinds = []
    for ours, theirs in blocks:
        if mask(ours) == mask(theirs): kinds.append('ours')
        elif row7(ours) and row7(theirs): kinds.append('theirs')
        else: kinds.append(None)
    if None in kinds:
        print('UNRESOLVED', path); continue
    it = iter(kinds)
    out = BLOCK.sub(lambda m: m.group(1) if next(it) == 'ours' else m.group(2), text)
    open(path, 'w', encoding='utf-8', newline='').write(out)
    print('RESOLVED', path)
