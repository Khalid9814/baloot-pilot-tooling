# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"; s = open(p).read()
anchor = "# Owner 2026-11-04 06:20Z: PRs labelled autopilot:first are fixed before other needs-fix PRs (CI cost plan).\n"
assert s.count(anchor) == 1
add = r'''# Ported from Aqar (owner 2026-11-07 «الأولوية للسلاسل المترابطة»): in every dependent stack of devtools/overlap-stacks.json the
# first still-open PR blocks the rest, so it gets autopilot:first (prep, merge slot and reviewers already honour that label).
for _hp in $(python3 -c 'import json,sys
for st in json.load(open("/home/khalid/work/codex-tasks/devtools/overlap-stacks.json")).get("stacks", []):
    print(" ".join(str(n) for n in st.get("prs", [])))' 2>/dev/null | while read -r _stack; do
      for _n in $_stack; do
        _st=$(gh pr view "$_n" -R "$R" --json state --jq .state 2>/dev/null)
        [ "$_st" = OPEN ] && { echo "$_n"; break; }
      done
    done | sort -u); do
  gh pr view "$_hp" -R "$R" --json labels --jq '[.labels[].name] | index("autopilot:first") != null' 2>/dev/null | grep -q true \
    || { gh pr edit "$_hp" -R "$R" --add-label autopilot:first > /dev/null 2>&1 && log "PR #$_hp heads a dependent stack: labelled autopilot:first"; }
done
''' + anchor
shutil.copy(p, p + ".bak-chain" + time.strftime("%H%M")); open(p, "w").write(s.replace(anchor, add)); print("ok")
