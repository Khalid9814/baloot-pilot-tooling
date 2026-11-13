#!/usr/bin/env python3
"""Supervisor 2026-10-30 (root fix, #1712 / #1743): list test cases removed or renamed against the merge base.
A removed title passes only if it still exists somewhere in the head's test files (moved) or is named in a
delivery/evidence/*.md file changed by this branch (mapped to deleted production code). Exit 1 otherwise."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent / 'sup'))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re, subprocess, sys
base = sys.argv[1]
TEST = re.compile(r'(^|/)(__tests__/|tests?/)|\.(test|spec)\.[cm]?[jt]sx?$|_test\.dart$')  # Baloot: Flutter tests too
TITLE = re.compile(r'''\b(?:it|test|integrationTest)(?:\.each\([^)]*\))?\(\s*(['"`])(.+?)\1''')
def git(*a): return subprocess.run(['git', *a], capture_output=True, text=True).stdout
removed, added = set(), set()
for line in git('diff', '-U0', base, 'HEAD', '--', '*.ts', '*.tsx', '*.js', '*.mjs', '*.cjs', '*.dart').splitlines():
    if line.startswith(('---', '+++')): continue
    m = TITLE.search(line)
    if not m: continue
    (removed if line.startswith('-') else added if line.startswith('+') else set()).add(m.group(2))
gone = sorted(t for t in removed - added)
if not gone: sys.exit(0)
tests = [f for f in git('ls-files').splitlines() if TEST.search(f)]
head_text = '\n'.join(open(f, encoding='utf-8', errors='ignore').read() for f in tests if f.endswith(('ts','tsx','js','mjs','cjs','dart')))
evid = [f for f in git('diff', '--name-only', base, 'HEAD').splitlines() if f.startswith('delivery/evidence/') and f.endswith('.md')]
def _pr_body():
    """Baloot: justifications live in the PR body (AGENTS/BRIEF forbid evidence files in the repo)."""
    import os, subprocess as _sp
    if os.path.exists('.autopilot/pr-body.md'):
        return open('.autopilot/pr-body.md', encoding='utf-8', errors='ignore').read()
    r = _sp.run(['gh', 'pr', 'view', '--json', 'body', '-q', '.body'], capture_output=True, text=True, timeout=60)
    return r.stdout if r.returncode == 0 else ''
evid_text = '\n'.join(open(f, encoding='utf-8', errors='ignore').read() for f in evid if __import__('os').path.exists(f)) + '\n' + _pr_body()
bad = [t for t in gone if t not in head_text and t not in evid_text]
if bad:
    print('Test cases removed or renamed without a mapping. For EACH title below either:')
    print('  (a) restore it unchanged (keep the original scenario and ADD new cases next to it), or')
    print('  (b) if its production code was deleted, or this PR INTENTIONALLY changes the behaviour it asserted, write the exact')
    print('      old title in a "Removed or changed tests" table in the PR BODY (Baloot: never an evidence file) with: the deleted code path or')
    print('      the intended behaviour change, and the replacement test title(s). Weakening a check is never a valid reason.')
    for t in bad: print('  -', t)
    sys.exit(1)
