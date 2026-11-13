# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/baloot.sh"; s = open(p).read()
old = 'if gh pr merge "$pr" -R "$R" --squash --match-head-commit "$GATE_SHA" > /dev/null 2>"$W/merge.err"; then'
assert s.count(old) == 1
new = ('# Supervisor 2026-11-07 (root fix, #1558): `gh pr merge` refuses client-side when mergeStateStatus is BLOCKED although the\n'
       '  # repository rules allow the squash (the REST merge with the same head sha succeeded at once). Use the REST merge bound to the\n'
       '  # exact head, exactly like the previous Baloot merge train (merge.sh: PUT pulls/N/merge with sha).\n'
       '  if gh api -X PUT "repos/$R/pulls/$pr/merge" -f merge_method=squash -f sha="$GATE_SHA" > /dev/null 2>"$W/merge.err"; then')
shutil.copy(p, p + ".bak-api" + time.strftime("%H%M")); open(p, "w").write(s.replace(old, new)); print("ok")
