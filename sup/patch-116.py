# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os, re
B = "/home/khalid/work/baloot-autopilot3/"; S = B + "baloot-state/"
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-116.{int(time.time())}")
# 1. requeued items keep their queue: a dedicated item goes back to dedicated-queue (lesson 116)
n = s.count('"$S/priority-queue/00-requeued-')
s = s.replace('"$S/priority-queue/00-requeued-', '"$(rq_dir "${PRIO_SRC:-$PRIO_FILE}")/00-requeued-')
anchor = "mirror_esc() {"
assert s.count(anchor) == 1
s = s.replace(anchor, '''# Lesson 116 (CI-READY-2-P1B2 was re-queued into the shared priority-queue and taken by slot 6 instead of dedicated slot 7):
# a re-queued item goes back to the queue it came from; an item whose TASK_CODE matches a dedicated-slot prefix goes to dedicated-queue.
rq_dir() {
  local tc d; tc=$(grep -m1 '^TASK_CODE:' "$1" 2>/dev/null | sed 's/^TASK_CODE: *//')
  for d in $(cat "$S"/dedicated-slot-* 2>/dev/null | tr -cd 'A-Za-z0-9._\\n-'); do
    case "$tc" in "$d"*) mkdir -p "$S/dedicated-queue"; echo "$S/dedicated-queue"; return ;; esac
  done
  echo "$S/priority-queue"
}
''' + anchor)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
# 2. B2/B3 packets: add the workflow-shape contract test that pins these workflows (recorded Claude-Codex scope agreement)
esc = S + "ESCALATE-notask-1109173839-s6"
b2 = open(esc).read()
b2 = re.sub(r"^REQUEUED:.*\n", "", b2, flags=re.M)
add = ("SCOPE AGREEMENT (Claude supervisor + Codex NO_TASK 2026-11-09T17:38Z, within the owner-approved #1688 split objective): "
       "EXPECTED_FILES also includes scripts/ci/ci-4x-workflow.test.mjs (it pins the shapes of the moved workflows). Update only the assertions for the lanes this slice moves.\n")
b2 = b2.replace("SAFETY_CHECK:", add + "SAFETY_CHECK:", 1)
os.makedirs(S + "dedicated-queue", exist_ok=True)
open(S + "dedicated-queue/03-1688-B2.md", "w").write(b2)
b3p = S + "dedicated-queue/04-1688-B3.md"
b3 = open(b3p).read()
if "ci-4x-workflow.test.mjs" not in b3:
    b3 = b3.replace("SAFETY_CHECK:", add.replace("this slice moves", "this slice moves (chaos, STAB-001A, governance)") + "SAFETY_CHECK:", 1)
    open(b3p, "w").write(b3)
os.rename(esc, esc + ".handled-requeued-dedicated")
t = open(B + "rules/standing-lessons.md").read()
t += '''
116. **(2026-11-09, CI-READY-2-P1B2 NO_TASK twice, taken by slot 6 instead of dedicated slot 7) Re-queued items keep their queue, and split packets list every contract test that pins the moved files.** prep.sh rq_dir() sends a re-queued item whose TASK_CODE matches a dedicated-slot prefix back to dedicated-queue. The B2/B3 packets now include scripts/ci/ci-4x-workflow.test.mjs by recorded Claude-Codex scope agreement within the owner-approved split objective (Codex named it in its NO_TASK). Before queuing a slice, git grep the moved file names in scripts/ and apps/*/src to find every test that pins them.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok", n)
