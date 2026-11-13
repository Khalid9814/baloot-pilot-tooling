# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()

# 1) before the fix prompt: dump the current PR body and add the instruction line
old1 = '''  printf '%s\\n' \\
    "You are fixing pull request #$fixpr (branch $br) of Khalid9814/baloot-platform after it left the merge slot. Work in this checkout." \\'''
assert s.count(old1) == 1, 'old1'
new1 = '''  # Supervisor 2026-11-08 (lesson 34, #1659): findings that require a PR-description change (LIBRARY_ADMISSION receipts, README_IMPACT,
  # authorship, scope records) had no channel in fix rounds, so every such round ended "no change". The agent now edits a copy of the body.
  rm -f .autopilot/pr-body-update.md
  gh pr view "$fixpr" -R "$R" --json body --jq .body > .autopilot/pr-body-current.md 2>/dev/null || rm -f .autopilot/pr-body-current.md
  printf '%s\\n' \\
    "You are fixing pull request #$fixpr (branch $br) of Khalid9814/baloot-platform after it left the merge slot. Work in this checkout." \\
    "PR DESCRIPTION: the current PR body is .autopilot/pr-body-current.md. If a finding requires changing the PR description (for example LIBRARY_ADMISSION entries with documentation receipts, README_IMPACT, authorship or scope records), write the COMPLETE corrected body to .autopilot/pr-body-update.md (keep every still-true section; only correct or add what the finding requires; never invent evidence you did not produce). The pilot applies it. Do not run gh pr edit yourself." \\'''
s = s.replace(old1, new1)

# 2) after codex_run of fix.md: apply the body update
old2 = '''  codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
  if [ -n "$(git diff --name-only --diff-filter=U)" ]'''
assert s.count(old2) == 1, 'old2'
new2 = '''  codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
  bodyupd=""
  if [ -s .autopilot/pr-body-update.md ] && [ -s .autopilot/pr-body-current.md ] && ! cmp -s .autopilot/pr-body-update.md .autopilot/pr-body-current.md; then
    if gh pr edit "$fixpr" -R "$R" --body-file .autopilot/pr-body-update.md > /dev/null 2>&1; then
      bodyupd=1; log "PR #$fixpr: PR description updated by the fix round (body-only findings)"
    else
      log "PR #$fixpr: PR description update FAILED (gh pr edit)"
    fi
  fi
  if [ -n "$(git diff --name-only --diff-filter=U)" ]'''
s = s.replace(old2, new2)

# 3) a body update is work: do not take the no-change exit
old3 = '''  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] && [ ! -e "$S/squash-$fixpr" ]; then
    log "PR #$fixpr fix round $((cnt + 1)) produced no change"'''
assert s.count(old3) == 1, 'old3'
new3 = '''  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] && [ ! -e "$S/squash-$fixpr" ] && [ -z "$bodyupd" ]; then
    log "PR #$fixpr fix round $((cnt + 1)) produced no change"'''
s = s.replace(old3, new3)
open(p, 'w').write(s)
print('patched')
