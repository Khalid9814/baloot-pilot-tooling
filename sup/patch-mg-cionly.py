# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/mergegate.sh"; s = open(p).read()
old = '  if [ -n "$_main_sha" ] && [ -e "$_gp" ]; then'
assert s.count(old) == 1
new = '''  if [ -e "$S/github-ci-only-$pr" ]; then
    # Owner exception (#1527 c6699296350): this PR's heavy lanes are judged by GitHub CI (required + every reported check on the
    # exact head, verified below/at merge); the local full gate is not re-run in the merge slot. Whitespace stays local.
    git -C "$W/repo" diff --check origin/main...HEAD > /dev/null || { log "PR #$pr merge held: git diff --check failed"; return 1; }
    log "PR #$pr gate: owner exception — heavy local gate skipped, GitHub CI on ${GATE_SHA:0:8} is authoritative"
  elif [ -n "$_main_sha" ] && [ -e "$_gp" ]; then'''
shutil.copy(p, p + ".bak-cionly" + time.strftime("%H%M")); open(p, "w").write(s.replace(old, new)); print("ok")
