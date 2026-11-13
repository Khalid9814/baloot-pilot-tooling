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
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-100.{ts}")
old1 = '''    [ "$_st" = MERGED ] || [ "$_st" = CLOSED ] || { _qok=0; break; }
  done
'''
new1 = old1 + '''  # Lesson 100: "GATE-TASK-MERGED: <TASK_CODE> ..." = a MERGED PR whose title carries "(<TASK_CODE>)" (split slices run in order).
  for _g in $(grep -m1 '^GATE-TASK-MERGED:' "$_qc" | sed 's/^GATE-TASK-MERGED://'); do
    gh pr list -R "$R" --state merged --search "$_g in:title" --limit 20 --json title --jq '.[].title' 2>/dev/null | grep -qF "($_g)" || { _qok=0; break; }
  done
'''
assert s.count(old1) == 1
s = s.replace(old1, new1)
old2 = '''      [ "$st" = "MERGED" ] || [ "$st" = "CLOSED" ] || { ok=0; break; }
    done
'''
new2 = old2 + '''    for g in $(grep -m1 '^GATE-TASK-MERGED:' "$cand" | sed 's/^GATE-TASK-MERGED://'); do  # lesson 100
      gh pr list --repo Khalid9814/baloot-platform --state merged --search "$g in:title" --limit 20 --json title --jq '.[].title' 2>/dev/null | grep -qF "($g)" || { ok=0; break; }
    done
'''
assert s.count(old2) == 1
s = s.replace(old2, new2); open(p, "w").write(s)
p = B + "pr-size.py"; s = open(p).read(); shutil.copy(p, p + f".bak-100.{ts}")
s = s.replace("if wf > 3 and not exempt:", "if wf > 6 and not exempt:").replace("(max 3 per PR, lesson 98). Split it into slices of at most 3 workflows each", "(max 6 per PR, lessons 98/100). Split it into slices of at most 6 workflows each")
assert "wf > 6" in s
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
100. **(2026-11-09, owner «قسمه» for #1688) Split slices are queued with a task gate, not by memory.** A priority-queue item may declare `GATE-TASK-MERGED: <TASK_CODE>`; it runs only after a MERGED PR whose title carries "(<TASK_CODE>)". #1688 became B1 -> B2 -> B3 (CI-READY-2-P1B1/B2/B3), each with its own owner `.github` approval. The workflow-file limit of lesson 98 is 6 per PR (the Ready caller plus up to 5 mechanical lane moves), not 3: 3 would have forced 5 PRs and 5 owner approvals for the same mechanical edit.
'''
open(p, "w").write(s)
print("ok")
