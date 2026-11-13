# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-127.{int(time.time())}")
old = '''      if [ "${#_nt[@]}" -gt 0 ] && ! timeout 900 node --test "${_nt[@]}" >> "$W/gate.log" 2>&1; then
        echo "### FAILED: node --test ${_nt[*]}" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract tests)"; return 1
      fi'''
new = '''      # Lesson 127 (#1691: the pinned set included ci-parity lifecycle tests that also fail on main, e.g. "stab-001a-qualification did not
      # run" without real PostgreSQL lanes): each pinned file runs alone; a file that fails is re-run on the merge-base. Failing there too =
      # pre-existing (logged, not the PR's); failing only on the PR head = the PR's failure.
      local _bad=() _pre=() _wt=""
      for _f in "${_nt[@]}"; do
        timeout 300 node --test "$_f" >> "$W/gate.log" 2>&1 && continue
        if [ -z "$_wt" ]; then _wt=$(mktemp -d); git worktree add -q --detach "$_wt/b" "$_cb" 2>/dev/null; ln -s "$PWD/node_modules" "$_wt/b/node_modules" 2>/dev/null; fi
        if [ -f "$_wt/b/$_f" ] && ! (cd "$_wt/b" && timeout 300 node --test "$_f" > /dev/null 2>&1); then _pre+=("$_f"); else _bad+=("$_f"); fi
      done
      [ -n "$_wt" ] && { git worktree remove --force "$_wt/b" 2>/dev/null; rm -rf "$_wt"; }
      [ "${#_pre[@]}" -gt 0 ] && { echo "### PRE-EXISTING on base ${_cb:0:8} (not this PR): ${_pre[*]}" >> "$W/gate.log"; log "PR #$_cp light gate: pinned tests also failing on base: ${_pre[*]}"; }
      if [ "${#_bad[@]}" -gt 0 ]; then
        echo "### FAILED: node --test ${_bad[*]} (pass on base ${_cb:0:8}, fail on this head)" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract tests: ${_bad[*]})"; return 1
      fi'''
assert s.count(old) == 1
s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
127. **(2026-11-09, #1691 light gate failing on ci-parity lifecycle tests that fail on main too) A pinned test is the PR's failure only if it passes on the base.** Lesson 124's pinned run treated any failure as the PR's. Now each pinned file runs alone; a failing file is re-run on the merge-base in a temporary worktree; failing there too = PRE-EXISTING (logged with the file names, not blocking), failing only on the PR head = the PR's failure (blocking, with the file name in the evidence).
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
