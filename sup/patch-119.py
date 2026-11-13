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
ts = int(time.time())
def atomic(p, s):
    tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
def patch(fn, old, new):
    p = B + fn; s = open(p).read(); shutil.copy(p, p + f".bak-119.{ts}")
    assert s.count(old) == 1, (fn, s.count(old)); atomic(p, s.replace(old, new))
# 1. merge slot: a checks failure during a GitHub outage is infrastructure (no fix round, re-queue), and no new PR enters the slot
patch("baloot.sh", '''send_back() { # kind, evidence-file [, judged sha]: free the merge slot; a prep slot fixes it while the next prepared PR merges
  local ev="$S/evidence-$pr.md"
  { echo "# Why PR #$pr left the merge slot ($1, $(date -u +%FT%TZ))"; cat "$2" 2>/dev/null; } > "$ev"''',
'''send_back() { # kind, evidence-file [, judged sha]: free the merge slot; a prep slot fixes it while the next prepared PR merges
  local ev="$S/evidence-$pr.md" _ghs
  # Lesson 119 (owner: check githubstatus.com before blaming the PR): a checks failure while GitHub reports an outage is infrastructure.
  if [ "$1" = checks ] && _ghs=$(bash "$D/sup/gh-status.sh"); then
    { echo "# Why PR #$pr left the merge slot (checks-infra: GitHub outage, $(date -u +%FT%TZ))"; echo "githubstatus.com: $_ghs"; echo "NOT a code failure: make NO code change; the checks re-run after the outage."; echo; cat "$2" 2>/dev/null; } > "$ev"
    log "PR #$pr: checks failed during a GitHub outage ($_ghs); classified as infrastructure, not a fix round"
  else
  { echo "# Why PR #$pr left the merge slot ($1, $(date -u +%FT%TZ))"; cat "$2" 2>/dev/null; } > "$ev"
  fi''')
patch("baloot.sh", '''bash "$D/sup/light-gate-sync.sh"  # lesson 110
# ---------- merge slot is free''', '''bash "$D/sup/light-gate-sync.sh"  # lesson 110
# Lesson 119: while GitHub reports an outage no PR takes the merge slot (its CI could not run or be trusted); logged once per outage.
if _ghs=$(bash "$D/sup/gh-status.sh"); then
  [ -e "$S/gh-outage-logged" ] || { touch "$S/gh-outage-logged"; log "GitHub outage ($_ghs): merge slot waits; nothing is sent back for it"; }
  exit 0
fi
[ -e "$S/gh-outage-logged" ] && { rm -f "$S/gh-outage-logged"; log "GitHub outage over: merge slot resumes"; }
# ---------- merge slot is free''')
# 2. ci-feedback: no cimismatch escalation for a failure during an outage
patch("sup/ci-feedback.sh", '''    f="$S/ESCALATE-cimismatch-$pr-${sha:0:8}"
''', '''    if _ghs=$(bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh); then  # lesson 119
      echo "$(date -u +%FT%TZ) ci-feedback: #$pr ${sha:0:8} ($wf) failed during a GitHub outage ($_ghs): not escalated" >> "$LOG"
      echo "$key" >> "$SEEN"; continue
    fi
    f="$S/ESCALATE-cimismatch-$pr-${sha:0:8}"
''')
# 3. watchdog: an outage is reported once; the no-merges alert is suppressed during it
patch("watchdog.py", '''merges = [t for t, msg in events if re.search(r"PR #\\d+ merged \\(", msg)]
if merges:''', '''merges = [t for t, msg in events if re.search(r"PR #\\d+ merged \\(", msg)]
# Lesson 119: during a GitHub outage the merge slot waits on purpose; report the outage instead of "no merges".
_ghs = sh("bash /home/khalid/work/baloot-autopilot3/sup/gh-status.sh")
if _ghs.startswith("OUTAGE"):
    alerts["github-outage"] = ("WARN", f"GitHub outage (githubstatus.com): {_ghs[7:160]}; merge slot waits, CI failures are not PR defects")
    merges = []
if merges:''')
t = open(B + "rules/standing-lessons.md").read()
t += '''
119. **(2026-11-09, GitHub Actions major outage; owner: «الطيار بنفسه يشيّك على صفحة حالة GitHub ... بدل ما يرفع تصعيد») GitHub's own status is checked before any CI failure is blamed on a PR.** sup/gh-status.sh is the one place that reads githubstatus.com (Actions, API Requests, Pull Requests, Git Operations, Webhooks; cached 2 min; a network error is UNKNOWN, never an outage). During an outage: no PR takes the merge slot (logged once), a checks send-back is classified checks-infra (no fix round, no code change), ci-feedback writes no cimismatch escalation, and the watchdog reports one "github-outage" WARN instead of "no merges".
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
