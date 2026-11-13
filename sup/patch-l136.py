#!/usr/bin/env python3
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
D = "/home/khalid/work/baloot-autopilot3"; p = D + "/baloot.sh"; b = open(p).read()
old = """  mainred=$(gh api "repos/$R/commits/$mainsha/check-runs?per_page=100" --paginate --jq '.check_runs[] | select(.status == "completed" and (.conclusion == "failure" or .conclusion == "timed_out")) | .name' 2>/dev/null | sort -u | head -5 | paste -sd, -)
"""
new = """  # Lesson 136 (first Nightly Security Scans run on c06a8a1b froze every merge): a SCHEDULED run on main's head (nightly scans) is not
  # a property a PR merge can break or fix; its failure goes to the supervisor as ESCALATE-nightly-<sha>, it never freezes merges.
  _sched=$(gh api "repos/$R/actions/runs?head_sha=$mainsha&event=schedule&per_page=50" --jq '.workflow_runs[].id' 2>/dev/null \\
    | while read -r _rid; do gh api "repos/$R/actions/runs/$_rid/jobs?per_page=100" --jq '.jobs[].name' 2>/dev/null; done | sort -u)
  _allred=$(gh api "repos/$R/commits/$mainsha/check-runs?per_page=100" --paginate --jq '.check_runs[] | select(.status == "completed" and (.conclusion == "failure" or .conclusion == "timed_out")) | .name' 2>/dev/null | sort -u)
  mainred=$(comm -23 <(printf '%s\\n' "$_allred" | sed '/^$/d') <(printf '%s\\n' "$_sched" | sed '/^$/d') | head -5 | paste -sd, -)
  _nightred=$(comm -12 <(printf '%s\\n' "$_allred" | sed '/^$/d') <(printf '%s\\n' "$_sched" | sed '/^$/d') | paste -sd, -)
  if [ -n "$_nightred" ] && [ ! -e "$S/nightlyred-$mainsha" ]; then
    touch "$S/nightlyred-$mainsha"; printf 'scheduled run red on main %s: %s (does not freeze merges, lesson 136)\\n' "$mainsha" "$_nightred" > "$S/ESCALATE-nightly-${mainsha:0:8}"
    log "scheduled run red on main ${mainsha:0:8} ($_nightred): escalated, merges NOT frozen (lesson 136)"
  fi
"""
assert b.count(old) == 1
b = b.replace(old, new)
open(p + ".tmp", "w").write(b); os.chmod(p + ".tmp", os.stat(p).st_mode); os.replace(p + ".tmp", p)
with open(D + "/rules/standing-lessons.md", "a") as f:
    f.write("""
136. **(2026-11-09 22:24Z, the first Nightly Security Scans run on main c06a8a1b failed two jobs and the main-red rule froze ALL merges)**
    Class: the freeze (lesson 88) treated every failed check run on main's head as "main is red", including SCHEDULED runs whose result
    no PR merge can break or fix. Rule: baloot.sh excludes jobs of event=schedule runs from the freeze; their failure becomes
    ESCALATE-nightly-<sha8> for the supervisor (security findings -> owner), and merges continue. Push/PR-event failures still freeze.
""")
print("ok")
