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
# 1. ack.sh refuses to silence a SPLIT alert unless a split record exists
p = B + "sup/ack.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-98.{ts}")
old = '''case "$key" in cycling-*) [[ "$reason" =~ rounds=[0-9]+ ]] || { echo "cycling ack needs rounds=<n>" >&2; exit 2; } ;; esac'''
new = old + '''
# Lesson 98 (owner 2026-11-09 «فيه خلل»: #1688 SPLIT alert acked at 12:47 instead of splitting): a cycling alert that says SPLIT
# can only be acked once baloot-state/split-<pr>.md records the owner-approved split plan.
case "$key" in cycling-*)
  _pr=${key#cycling-}
  if grep -E "CRIT cycling-$_pr .*SPLIT" "$S/ALERTS.log" 2>/dev/null | tail -1 | grep -q . && [ ! -s "$S/split-$_pr.md" ]; then
    echo "REFUSED: #$_pr has a SPLIT alert (owner rule). Propose the split to the owner and record it in baloot-state/split-$_pr.md first." >&2; exit 3
  fi ;;
esac'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
# 2. pr-size: above FAIL is no longer soft for .github-heavy / multi-workflow PRs; and the soft band needs a split plan after 3 review blocks
p = B + "pr-size.py"; s = open(p).read(); shutil.copy(p, p + f".bak-98.{ts}")
old = '''if FAIL < total <= HARD and not exempt:'''
new = '''# Lesson 98 (owner «800 سطر عشر مرات يدور!», #1688 1,111 lines across 9 workflows): the soft band is closed. Above FAIL a PR
# must be split unless the supervisor exempts the branch with the owner's approval. Moving more than 3 workflows in one PR is also a split.
wf = sum(1 for l in out.splitlines() if l.split("\\t", 2)[-1].startswith(".github/workflows/"))
if wf > 3 and not exempt:
    print(f"pr-size: {wf} workflow files changed in one PR (max 3 per PR, lesson 98). Split it into slices of at most 3 workflows each, 'slice k of N'.")
    sys.exit(1)
if FAIL < total <= HARD and not exempt:
    print(f"pr-size: {total} > {FAIL} changed lines (lesson 98: no soft band any more). Split it: keep ONE concern, 'slice 1 of N' in the PR body.")
    sys.exit(1)
if False:'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
98. **(2026-11-09, owner «800 سطر عشر مرات يدور!» / «فيه خلل») Large PRs are split BEFORE they cycle, and a SPLIT alert is never silenced.** #1688 (1,111 lines, 9 heavy workflows moved at once) passed pr-size's soft band (1000-2000 allowed "unless review requires a split"), then cycled 10 rounds, each round hitting a different workflow; the supervisor acked the watchdog's "SPLIT per owner rule" alert instead of splitting. Now: pr-size fails above 1000 changed lines and above 3 workflow files per PR (exempt only through size-exempt-branches.txt with owner approval); sup/ack.sh refuses to ack a cycling alert that says SPLIT until baloot-state/split-<pr>.md records the split plan approved by the owner. When planning a split, size the parts evenly (the first #1686 split left part B with most of the work).
'''
open(p, "w").write(s)
print("ok")
