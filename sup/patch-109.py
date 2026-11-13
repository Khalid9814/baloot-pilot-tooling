# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-109.{int(time.time())}")
old = '''  if [ -n "$_cp" ] && { [ "$_ciot" = 1 ] || [ -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ]; }; then'''
new = '''  # Lesson 109 (#1690 = CI-READY-2-P1B1 ran the FULL heavy gate in its first fix round): a task marker must follow the task into its
  # PR. Fix rounds have no task.md, so a numeric PR whose title carries "(<TASK_CODE>)" of a github-ci-only-task-<TASK_CODE> marker gets
  # the PR marker written once, and the light gate applies from then on.
  if [ "$_ciot" = 0 ] && [[ "$_cp" =~ ^[0-9]+$ ]] && [ ! -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ]; then
    local _ptitle; _ptitle=$(gh pr view "$_cp" -R "$R" --json title -q .title 2>/dev/null)
    for _tm in /home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-task-*; do
      [ -e "$_tm" ] || continue
      case "$_ptitle" in *"(${_tm##*github-ci-only-task-})"*)
        echo "$(cat "$_tm") -> PR #$_cp (lesson 109)" > "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp"
        log "PR #$_cp: task marker ${_tm##*github-ci-only-task-} carried to the PR (light gate)"; break ;;
      esac
    done
  fi
''' + old
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
109. **(2026-11-09, #1690 = CI-READY-2-P1B1: its first fix round ran the full heavy local gate for 30+ min) Task markers follow the task into its PR.** github-ci-only-task-<TASK_CODE> matched only runs that have task.md (the implementing run); fix rounds look for github-ci-only-<PR>. gate.sh now writes the PR marker once when the PR title carries "(<TASK_CODE>)" of a task marker, so every later round of that PR uses the light gate. The supervisor writes the PR marker directly when it sees the PR open.
'''
open(p, "w").write(t)
print("ok")
