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
ts = int(time.time())
# item 13: merge freeze while main CI is red (only autopilot:priority may merge)
p = B + "baloot.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-88.{ts}")
old = 'prio=$(gh pr list -R "$R" --state open --limit 200 --label autopilot:priority --json number --jq \'.[0].number // empty\')\n'
new = old + '''# Lesson 88 (Aqar item 13): main red -> freeze. Only failure/timed_out/cancelled-free check runs on main's head count (skips are by design, #721 c6447681111).
mainsha=$(gh api "repos/$R/commits/main" --jq .sha 2>/dev/null)
if [ -n "$mainsha" ]; then
  mainred=$(gh api "repos/$R/commits/$mainsha/check-runs?per_page=100" --paginate --jq '.check_runs[] | select(.status == "completed" and (.conclusion == "failure" or .conclusion == "timed_out")) | .name' 2>/dev/null | sort -u | head -5 | paste -sd, -)
  if [ -n "$mainred" ]; then
    [ -e "$S/mainred-$mainsha" ] || { touch "$S/mainred-$mainsha"; printf 'main %s red: %s\\n' "$mainsha" "$mainred" > "$S/ESCALATE-mainred"; log "main ${mainsha:0:8} is red ($mainred): merge freeze, only autopilot:priority merges"; }
    [ -z "$prio" ] && { log "merge slot frozen: main ${mainsha:0:8} red ($mainred)"; exit 0; }
  else rm -f "$S/ESCALATE-mainred"; fi
fi
'''
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
# item 11: PASS with unresolved review threads -> CHANGES
p = B + "baloot-autoreview-cloud.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-88.{ts}")
old = '''  if [ "$v" = PASS ]; then
    # deep review 2026-11-08: a failed mark'''
new = '''  if [ "$v" = PASS ]; then
    # Lesson 88 (Aqar item 11): a PASS while review threads are unresolved is not a PASS (fail closed on API error).
    ut=$(gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{isResolved}}}}}' -f o="${R%/*}" -f r="${R#*/}" -F n="$n" --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then "many" else ([.data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not)] | length) end' 2>/dev/null)
    if [ -z "$ut" ]; then log "cloud #$n ${h:0:8} PASS but threads unreadable; will retry"; continue; fi
    if [ "$ut" != 0 ]; then
      { echo "# Why PR #$n left the queue (review, $ts)"; echo "Cloud reviewer gave PASS on $h but $ut review thread(s) are unresolved. Answer each with evidence and resolve it, or fix it."; } > "$S/evidence-$n.md"
      gh pr edit "$n" -R $R --remove-label autopilot:prepared --add-label autopilot:needs-fix >/dev/null 2>&1
      rm -f "$b"; touch "$AR/done/$n-$h"; alog "AUTOREVIEW #$n ${h:0:8} PASS->CHANGES ($ut unresolved threads)"; continue
    fi
    # deep review 2026-11-08: a failed mark'''
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
