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
learned = ' $( [ -s "$S/ci-feedback-learned.md" ] && echo "$S/ci-feedback-learned.md" )'
for f, old in (("prep.sh", '"$D/rules/standing-lessons.md") >> "$3.log"'),
               ("baloot.sh", '"$D/rules/standing-lessons.md") >> "$3.log"')):
    p = B + f; s = open(p).read(); shutil.copy(p, p + f".bak-89.{ts}")
    assert s.count(old) == 1, f
    s = s.replace(old, '"$D/rules/standing-lessons.md"' + learned + ') >> "$3.log"')
    open(p, "w").write(s)
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-89.{ts}")
old = "GATE_PROMPT='Before you commit, "
new = ("GATE_PROMPT='EDGE-CASE SELF-REVIEW (lesson 89): before committing, list for each changed function the empty, null, "
       "duplicate, stale-stateVersion, wrong-player, hidden-card and timeout inputs, and confirm a test covers each one that applies; "
       "add the missing tests. Before you commit, ")
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read(); shutil.copy(p, p + f".bak-89.{ts}")
s += '''
86. **(2026-11-09, owner: keep the exact-tree cache, develop it with measurement) Gate speed is measured, not assumed.** gate.py writes one line per run to baloot-state/gate-speed-stats.tsv (steps, cached steps, estimated seconds saved from the last real duration, area-skipped lanes, pre-existing-on-main lanes, seconds actually run). The cache key stays HEAD^{tree}+command (unchanged by owner order). Judge every speed change from this file, never from one run.

87. **(2026-11-09, Aqar transfer items 10 and 12) No lost items, prompt bot re-requests.** REQUEUED counters are parsed with sed (first number only; the old grep -oE printed every number on the line and escalated too early). A priority task that produces no change twice escalates as ESCALATE-noprogress. Codex bot on the gate sha: request, re-request at 8 min, third request 10 min later, ESCALATE-botwait 15 min after that (measured over 72 h: 60/60 answered, median 2.1 min, p90 3.9, max 10.8).

88. **(2026-11-09, Aqar transfer items 11 and 13) Fail closed on review and on a red main.** A cloud-review PASS while any review thread is unresolved becomes CHANGES (needs-fix with the reason); unreadable threads mean retry, never PASS. When main's head has a failure/timed_out check run, the merge slot freezes (only autopilot:priority merges) and ESCALATE-mainred is written; skipped lanes do not count as red (#721 c6447681111).

89. **(2026-11-09, Aqar transfer item 7) Every writer sees the learned rules.** baloot-state/ci-feedback-learned.md is appended to every Codex prompt with the standing lessons, and GATE_PROMPT starts with an EDGE-CASE SELF-REVIEW (empty/null/duplicate/stale stateVersion/wrong player/hidden card/timeout) so missing tests are added before the commit, not found by CI.
'''
open(p, "w").write(s)
print("ok")
