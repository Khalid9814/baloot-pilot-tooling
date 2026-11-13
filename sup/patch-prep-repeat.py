# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read()
shutil.copy(p, p.replace("prep.sh", f"bak-prep.sh.74.{int(time.time())}"))
old = '    log "PR #$pr pre-review blocked"; return 1\n'
new = ('    log "PR #$pr pre-review blocked"\n'
       '    # Lesson 74 (owner 2026-11-09 «المفترض ما تتكرر»): the SAME blocking finding three reviews in a row means more rounds will not\n'
       '    # help (#1686: 32 rounds on evidence the process made impossible). Stop the loop and hand it to the supervisor with that reason.\n'
       '    local sig prev n=1; sig=$(python3 -B /home/khalid/work/baloot-autopilot3/sup/block-sig.py "$W/review.out" 2>/dev/null)\n'
       '    if [ -n "$sig" ]; then\n'
       '      read -r prev n < "$S/block-sig-$pr" 2>/dev/null || { prev=""; n=0; }\n'
       '      if [ "$sig" = "$prev" ]; then n=$((n + 1)); else n=1; fi\n'
       '      echo "$sig $n" > "$S/block-sig-$pr"\n'
       '      if [ "$n" -ge 3 ]; then\n'
       '        gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --add-label autopilot:escalated > /dev/null\n'
       '        echo "$pr repeat-finding $S/evidence-$pr.md" > "$S/ESCALATE-$pr"; rm -f "$S/block-sig-$pr"\n'
       '        log "PR #$pr: the same review finding blocked $n reviews in a row; escalated (check whether the process makes the fix impossible)"\n'
       '        wake_sup "rep-$pr" "PR #$pr: SAME review finding blocked $n reviews in a row (lesson 74). Check the process, not the code: is the required fix or evidence impossible at this stage? Evidence: baloot-state/evidence-$pr.md; handle ESCALATE-$pr."\n'
       '      fi\n'
       '    fi\n'
       '    return 1\n')
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
