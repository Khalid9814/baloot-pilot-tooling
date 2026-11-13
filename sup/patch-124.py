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
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-124.{int(time.time())}")
old = '''    if git diff --check "$_cb" HEAD >/dev/null 2>&1; then log "PR #$_cp light gate passed; heavy checks left to GitHub CI (owner exception)"; return 0; fi'''
new = '''    # Lesson 124 (#1691 passed the light gate, then GitHub "Ready workflow contracts :: Test S17a PostgreSQL workflow contract" failed):
    # the light gate skips HEAVY lanes only. Every fast contract test that pins a file this PR changes runs here: node tests under
    # scripts/ and apps/api *.ci.spec.ts files that name a changed .github/workflows file or a changed script (git grep, the same rule
    # as lesson 116), plus the tests the PR itself changes. Bounded to 60 files, 15 min.
    local _ch _pin=() _f _spec=()
    _ch=$(git diff --name-only "$_cb" HEAD)
    while IFS= read -r _f; do [ -n "$_f" ] && _pin+=("$_f"); done < <(
      { for _w in $(printf '%s\\n' "$_ch" | grep -E '^\\.github/workflows/.+\\.ya?ml$|^scripts/.+\\.(mjs|sh)$' | xargs -r -n1 basename); do
          git grep -l -F "$_w" -- 'scripts/*.test.mjs' 'scripts/**/*.test.mjs' 'apps/api/src/**/*.ci.spec.ts' 2>/dev/null; done
        printf '%s\\n' "$_ch" | grep -E '(^scripts/.+\\.test\\.mjs|\\.ci\\.spec\\.ts)$'; } | sort -u | while read -r _x; do [ -f "$_x" ] && echo "$_x"; done | head -60)
    if [ "${#_pin[@]}" -gt 0 ]; then
      for _f in "${_pin[@]}"; do case "$_f" in apps/api/*) _spec+=("${_f#apps/api/}") ;; esac; done
      local _nt=(); for _f in "${_pin[@]}"; do case "$_f" in scripts/*) _nt+=("$_f") ;; esac; done
      echo "### light gate: pinned contract tests (${#_pin[@]}): ${_pin[*]}" >> "$W/gate.log"
      if [ "${#_nt[@]}" -gt 0 ] && ! timeout 900 node --test "${_nt[@]}" >> "$W/gate.log" 2>&1; then
        echo "### FAILED: node --test ${_nt[*]}" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract tests)"; return 1
      fi
      if [ "${#_spec[@]}" -gt 0 ] && ! timeout 900 npm --prefix apps/api exec vitest -- run "${_spec[@]}" >> "$W/gate.log" 2>&1; then
        echo "### FAILED: vitest ${_spec[*]}" >> "$W/gate.log"; log "PR #$_cp light gate failed (pinned contract specs)"; return 1
      fi
    fi
''' + old
assert s.count(old) == 1
s = s.replace(old, new)
tmp = p + ".tmp"; open(tmp, "w").write(s); os.chmod(tmp, os.stat(p).st_mode); os.replace(tmp, p)
t = open(B + "rules/standing-lessons.md").read()
t += '''
124. **(2026-11-09, #1691: light gate passed, GitHub "Ready workflow contracts :: Test S17a PostgreSQL workflow contract" failed, a whole CI round spent) The light gate skips heavy lanes, never the fast contract tests.** The light gate now runs, before the push, every scripts/**/*.test.mjs and apps/api/src/**/*.ci.spec.ts that names a workflow or script the PR changes (git grep, the lesson-116 rule applied mechanically) plus the tests the PR changes (node --test / vitest, bounded). Heavy real-PostgreSQL lanes stay on GitHub CI.
'''
open(B + "rules/standing-lessons.md", "w").write(t)
print("ok")
