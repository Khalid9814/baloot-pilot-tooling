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
old = '  for path in "${paths[@]}"; do case "$path" in .github|.github/*|docs/rules|docs/rules/*|production/secrets|production/secrets/*) log "PR #$pr merge held: owner-reserved path $path"; return 1 ;; esac'
assert s.count(old) == 1, "anchor"
new = '''  # Supervisor 2026-11-07: an owner pre-approval of an EXACT .github diff is honoured only while the PR's .github diff is
  # byte-identical to the approved one: baloot-state/owner-approved-github-<pr> holds "<sha256 of git diff origin/main...HEAD -- .github> <approval link>".
  local _ghok=""
  if [ -s "$S/owner-approved-github-$pr" ] && [ -d "$W/repo" ]; then
    local _want _have
    _want=$(awk '{print $1; exit}' "$S/owner-approved-github-$pr")
    _have=$(git -C "$W/repo" diff origin/main...HEAD -- .github | sha256sum | cut -d" " -f1)
    [ -n "$_want" ] && [ "$_want" = "$_have" ] && _ghok=1
  fi
  for path in "${paths[@]}"; do case "$path" in .github|.github/*) [ -n "$_ghok" ] && continue ;; esac
    case "$path" in .github|.github/*|docs/rules|docs/rules/*|production/secrets|production/secrets/*) log "PR #$pr merge held: owner-reserved path $path"; return 1 ;; esac'''
shutil.copy(p, p + ".bak-gh" + time.strftime("%H%M")); open(p, "w").write(s.replace(old, new)); print("ok")
