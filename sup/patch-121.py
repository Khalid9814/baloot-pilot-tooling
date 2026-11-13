# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "baloot-autoreview-cloud.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-121.{int(time.time())}")
old = '''      rm -f "$b"; touch "$AR/done/$n-$h"; alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads)"; continue'''
new = '''      echo "$sid" > "$C/passpending-$n-$h"  # lesson 121: the PASS stands once the threads are resolved on this same head
      rm -f "$b"; touch "$AR/done/$n-$h"; alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads; PASS pending)"; continue'''
assert s.count(old) == 1
s = s.replace(old, new)
# at the start of the collection loop: settle pending passes whose threads are now all resolved on the SAME head
anchor = "for b in "
i = s.find(anchor)
assert i > 0
block = '''# Lesson 121 (#1647 stuck 6 h "waits for the auto-review PASS"): lesson 88 turned a PASS with open threads into CHANGES and marked the
# head done; the fix round only answered/resolved the threads (no new commit), so the same head was never reviewed again. A pending PASS
# is settled here: same head still open, zero unresolved threads -> the reviewer's PASS on this exact head is recorded.
for pp in "$C"/passpending-*; do
  [ -e "$pp" ] || continue
  _pn=$(basename "$pp" | cut -d- -f2); _ph=$(basename "$pp" | cut -d- -f3)
  _cur=$(gh api "repos/$R/pulls/$_pn" --jq '"\\(.state) \\(.head.sha)"' 2>/dev/null)
  [ -n "$_cur" ] || continue
  [ "$_cur" = "open $_ph" ] || { rm -f "$pp"; continue; }
  _ut=$(gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$_pn" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null)
  if [ "$_ut" = 0 ] && bash "$A/sup/review.sh" "$_pn" --mark >> "$LOG" 2>&1; then
    rm -f "$pp"; alog "AUTOREVIEW #$_pn ${_ph:0:8} PASS (pending PASS settled: threads now resolved, same head; lesson 121)"
  fi
done
'''
s = s[:i] + block + s[i:]
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
121. **(2026-11-09, #1647 prepared but waiting 6 h for an auto-review PASS that could never come) A gate that blocks must also define how it unblocks.** Lesson 88 converted a cloud PASS with open threads into CHANGES and marked that head done; the fix round only resolved the threads (no new commit), so the same head was never reviewed again. The PASS is now kept as baloot-cloud passpending-<pr>-<sha>; each scan settles it (review.sh --mark) once that same head has zero unresolved threads; a new head drops it. Every new blocking rule needs a tested exit path.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok", i)
