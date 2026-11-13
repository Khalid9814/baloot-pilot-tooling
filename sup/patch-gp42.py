# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/gate.sh'
s = open(p).read()
old = '''GATE_PROMPT='Before you commit, run the Baloot local gate exactly as the autopilot will: python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main (it selects the repository checks GitHub CI runs without a database: lint, typecheck, verifiers, the node/vitest tests affected by your change, file-size budget, workflow contracts), plus git diff --check origin/main.'''
assert s.count(old) == 1
new = '''# Supervisor 2026-11-08 (lesson 42, slot 2 ran 153 min on #1647): agents ran the FULL gate.py themselves and the pilot then ran the
# same gate right after the commit, so every round took a heavy-check slot twice and agents queued for slots for 20-40 min.
# The pilot gate (and its Codex fix pass) stays the authority; agents run only what proves THEIR change.
GATE_PROMPT='Before you commit, prove your change with FOCUSED checks only: re-run each command that failed in the evidence, the node/vitest tests of the files you changed (through bash /home/khalid/work/baloot-autopilot3/heavy.sh <cmd> when they need a database or a heavy suite), npm run lint when you changed lint-covered files, and git diff --check origin/main. Do NOT run the full gate.py yourself: the autopilot runs the complete Baloot local gate (python3 /home/khalid/work/codex-tasks/devtools/gate.py "$PWD" --base origin/main) right after your commit and gives you its failures if any.'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('42. (2026-11-08, slot 2 ran 153 min on #1647) Never run the same heavy gate twice per round. Agents ran the full gate.py and the pilot ran it again after the commit, so every round took a heavy-check slot twice and agents waited 20-40 min for slots. Agents now run focused checks only (the failing commands and the tests of their changed files); the pilot gate after the commit stays the authority.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T15:15Z ALERT slot2 153 min (#1647 r6): agent waiting in heavy.sh, both heavy slots held (pilot gate #1659 + agent full gate.py #1665). ROOT FIX lesson 42: GATE_PROMPT no longer asks agents to run the full gate.py (pilot runs it after commit); focused checks only. Halves heavy-slot demand per round.\n')
print('ok')
