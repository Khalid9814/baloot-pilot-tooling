# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/sup/selftest.sh'
s = open(p).read()
end = 'echo "selftest: $pass passed, $fail failed"; [ "$fail" = 0 ]'
assert s.count(end) == 1
case = r'''# 8. lesson 36 (#1685 starved 566 min): fair order = first-labelled, then oldest last claim, never claimed first
T8=$(mktemp -d); echo $(( $(date +%s) - 100 )) > "$T8/lastclaim-1647"; date +%s > "$T8/lastclaim-1659"
o=$(printf '1659 0\n1685 0\n1647 0\n1675 1\n' | S="$T8" bash "$(dirname "$0")/fair-order.sh"); rm -rf "$T8"
[ "$o" = "1675 1685 1647 1659 " ] && ok "fair order (starved PR not overtaken by cycling PRs)" || bad "fair order ($o)"
# 9. lesson 34 (#1659): fix rounds hand the PR body over and apply pr-body-update.md
_prep_text="$PILOT_TEST_ROOT/prep-expanded.sh"
python3 -B "$A/sup/checks/prep_source.py" "$A/prep.sh" > "$_prep_text" || exit 1
grep -q 'pr-body-update.md' "$_prep_text" && grep -q -- '--body-file .autopilot/pr-body-update.md' "$_prep_text" \
  && ok "fix rounds can update the PR body" || bad "fix rounds cannot update the PR body"
# 10. lesson 35: clean-runs runs on non-khalidWorks hosts too
grep -q 'BALOOT_HOST:-khalidWorks}" != khalidWorks ] && \[ -z "$(find "$S/.last-clean"' "$_prep_text" \
  && ok "clean-runs scheduled on sknana" || bad "clean-runs not scheduled on sknana"
'''
s = s.replace(end, case + end)
open(p, 'w').write(s)
L = '/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md'
open(L, 'a').write('36. (2026-11-08, #1685 waited 566 min) The fix queue must be fair. Needs-fix PRs were ordered by number only, so PRs that kept cycling back always took the free seat first. Order is now: autopilot:first, then the PR with the oldest central last-claim stamp (written by sup/claim.sh, synced to sknana). Capacity is never an accepted reason for a starved PR.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T14:20Z ROOT FIX lesson 36 (owner: starvation must not recur): sup/fair-order.sh (first label, then oldest lastclaim stamp); claim.sh writes lastclaim-<pr> atomically; cmdlink syncs lastclaim-* to sknana; seeded stamps for running PRs; selftest cases 8-10 (fair order, body channel, sknana clean).\n')
print('ok')
