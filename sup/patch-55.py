# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()
old = '''     grep -qE '^# Local CI gate summary: [0-9]+ passed, 0 failed, [1-9][0-9]* infrastructure' "$S/evidence-$fixpr.md" 2>/dev/null; then _infra_only=1; fi'''
assert s.count(old) == 1
new = old + '''
  # Lesson 55 (#1681 at 19:01Z: infra-only evidence skipped the agent although an owner-approved scope guidance was waiting):
  # supervisor guidance newer than the evidence is work to do, so the agent runs.
  if [ -n "$_infra_only" ] && [ -f "$S/guidance-$fixpr.md" ] && [ "$S/guidance-$fixpr.md" -nt "$S/evidence-$fixpr.md" ]; then
    _infra_only=""; log "PR #$fixpr: infrastructure-only evidence, but newer supervisor guidance is waiting; the agent runs"
  fi'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('55. (2026-11-08, #1681) An "infra-only, no agent" shortcut must never skip pending supervisor guidance: guidance newer than the last evidence always gets an agent round.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T19:08Z ROOT FIX lesson 55: lesson-53 infra-only shortcut skipped #1681 owner-approved tsconfig guidance (19:01Z round runs gate without Codex). Now guidance newer than evidence forces the agent. #1681 current round will finish gate-only; next round applies guidance.\n')
print('ok')
