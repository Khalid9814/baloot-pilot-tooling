# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()
anchor = '''# Supervisor 2026-11-08 (deep review): decide escalation right after the claim, BEFORE the expensive clone/npm/PostgreSQL setup.'''
assert s.count(anchor) == 1
add = '''# Owner 2026-11-08 («اعتمد», #1527 c6726573720, lesson 59): Dependabot PRs use the GitHub-CI-only local gate (light checks here,
# required GitHub CI at the merge gate). The local gate can never pass on them (Codex commit trailers, composite resolver).
for _dp in ${fixpr:-} ${adopt:-}; do
  [ -e "$S/github-ci-only-$_dp" ] && continue
  if [ "$(gh pr view "$_dp" -R "$R" --json author --jq .author.login 2>/dev/null)" = "app/dependabot" ]; then
    echo "owner 2026-11-08 #1527 c6726573720 (Dependabot PRs)" > "$S/github-ci-only-$_dp" && log "PR #$_dp (Dependabot): GitHub-CI-only local gate per owner decision"
  fi
done
'''
s = s.replace(anchor, add + anchor)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('59. (2026-11-08, #1685, owner «اعتمد» #1527 c6726573720) Dependabot PRs get the GitHub-CI-only local gate automatically (prep.sh marks them on claim); the required GitHub checks and the exact-diff .github approval still gate the merge.\n')
print('ok')
