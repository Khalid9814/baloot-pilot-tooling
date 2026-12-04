#!/bin/bash
# Owner 2026-11-08 («الطيار يحتاج تطوير اكثر فيه ثغرات»): regression self-test of the pilot's decision logic on REAL past cases.
# Offline REST replay + complete regression suite, with private state only.
# Run after EVERY pilot change; exit 0 only if all cases pass.
set -uo pipefail
# The supervisor/CI supplies the reviewed parent; wrappers inherit these inputs.
# A fixture subprocess must supply its own parent through this same channel.
: "${TRUSTED_PR_BASE:?set the reviewed parent commit for the size ratchet}"
_size_options=()
case "${PILOT_SIZE_BOOTSTRAP_MIGRATION:-0}" in
  0) ;;
  1) _size_options=(--migration) ;;
  *) echo 'selftest: PILOT_SIZE_BOOTSTRAP_MIGRATION must be 0 or 1' >&2; exit 1 ;;
esac
export PILOT_TREE=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
if [ -z "${PILOT_TEST_ROOT:-}" ]; then
  exec bash "$PILOT_TREE/sup/test-isolated.sh" bash "$PILOT_TREE/sup/selftest.sh" "$@"
fi
export BALOOT_STATE="$PILOT_TEST_ROOT/selftest-state"
mkdir -p "$BALOOT_STATE"
A=$PILOT_TREE; export R=${R:-Khalid9814/baloot-platform}
# Historical cases are deterministic REST fixtures; online observation is separate.
export PATH="$A/sup/tests/e2e/bin:$PATH"
echo "selftest: offline historical REST replay against $A"
pass=0; fail=0
ok()  { pass=$((pass+1)); echo "PASS  $1"; }
bad() { fail=$((fail+1)); echo "FAIL  $1"; }
python3 -c 'import pyparsing' && ok "runtime dependency python3-pyparsing" || bad "missing runtime dependency python3-pyparsing"
for f in "$A"/*.sh "$A"/sup/*.sh "$PILOT_TEST_TOOLS_ROOT/sknana-tools/cmdlink.sh"; do bash -n "$f" 2>/dev/null || bad "bash -n $f"; done
for f in "$A"/watchdog.py "$A"/governor.py "$CODEX_TASKS_DEVTOOLS/gate.py" "$CODEX_TASKS_DEVTOOLS/overlapcheck.py"; do
  # Explicit compilation ignores PYTHONDONTWRITEBYTECODE. Its outputs belong in
  # the private run; other children can still read installed stdlib caches.
  PYTHONPYCACHEPREFIX="$PILOT_TEST_ROOT/cache" python3 -m py_compile "$f" 2>/dev/null || bad "py_compile $f"; done
python3 -B "$A/sup/checks/size_guard.py" --root "$A" \
  --tools-root "$PILOT_TEST_TOOLS_ROOT" --git-root "${PILOT_SIZE_GIT_ROOT:-$A}" --base "$TRUSTED_PR_BASE" "${_size_options[@]}" \
  && ok "syntax of every pilot script; size ratchet" || bad "script size ratchet"
python3 -B "$A/sup/ci/format_guard.py" \
  --git-root "${PILOT_SIZE_GIT_ROOT:-$A}" \
  --base "$TRUSTED_PR_BASE" --head HEAD \
  && ok "Python format guard" || bad "Python format guard"

# 1. #1684 merged with 2 failed chaos jobs: the checks judge MUST report them
out=$(bash "$A/sup/checks-judge.sh" 6ee310220bd505a7aea46da0925605f532ec24d7); rc=$?
nbad=$(printf '%s\n' "$out" | awk -F'\t' 'NF && $3!="success" && $3!="skipped" && $3!="neutral"' | wc -l)
[ $rc = 0 ] && [ "$nbad" = 2 ] && grep -q 'api-chaos-worker	completed	failure' <<<"$out" && ok "checks-judge flags #1684's 2 failed jobs" || bad "checks-judge #1684 (rc=$rc bad=$nbad)"
# 2. #1687 is all green: no failure, every required context success
out=$(bash "$A/sup/checks-judge.sh" b4d6385f2d279c6eb12bc05e8560d9781aff331e); rc=$?
nbad=$(printf '%s\n' "$out" | awk -F'\t' 'NF && $3!="success" && $3!="skipped" && $3!="neutral"' | wc -l)
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique')
miss=""; while IFS= read -r q; do [ -n "$q" ] || continue
  printf '%s\n' "$out" | awk -F'\t' -v n="$q" '(substr($1, length($1) - length(n) - 2) == " / " n) && $3 == "success" {f=1} END {exit !f}' || miss="$miss $q"
done <<< "$(echo "$REQUIRED" | jq -r '.[]')"
[ $rc = 0 ] && [ "$nbad" = 0 ] && [ -z "$miss" ] && [ "$(echo "$REQUIRED" | jq length)" -ge 5 ] && ok "checks-judge: #1687 green, all $(echo "$REQUIRED" | jq length) required contexts success" || bad "checks-judge #1687 (rc=$rc bad=$nbad miss=$miss)"
# 3. review verdict must be a LINE for the exact sha (quoted PASS inside a CHANGES body must not count)
sha=b4d6385f2d279c6eb12bc05e8560d9781aff331e
v=$(printf '%s\n' "> Claude review PASS at head $sha" "Claude review CHANGES REQUESTED at head $sha" | python3 -c '
import re,sys; sha=sys.argv[1]; last=None
for m in re.finditer(r"(?m)^Claude review (PASS|CHANGES REQUESTED) at head ([0-9a-f]{40})\b", sys.stdin.read()):
    if m.group(2)==sha: last=m.group(1)
print(last)' "$sha")
[ "$v" = "CHANGES REQUESTED" ] && ok "review verdict anchoring (quoted PASS ignored)" || bad "review verdict anchoring ($v)"
# 4. final-state body refuses a different head
bash "$A/sup/final-state-body.sh" 1687 0000000000000000000000000000000000000000 --dry-run >/dev/null 2>&1 && bad "final-state accepted wrong head" || ok "final-state refuses a wrong head"
# 5. trial parser: ISO date / far future / ms epoch must NOT enable the trial
t=$(mktemp); for val in "2026-11-09T07:23Z" "1794208985000" "9999999999"; do echo "$val" > "$t"; _tu=$(head -1 "$t")
  if [[ $_tu =~ ^[0-9]{10}$ ]] && [ "$(date +%s)" -lt "$_tu" ] && [ "$_tu" -le $(( $(stat -c %Y "$t") + 86400 )) ]; then bad "trial parse accepted '$val'"; else ok "trial parse rejects '$val'"; fi; done; rm -f "$t"
# 6. claim.sh: one holder; foreign identity cannot release; owner can
S=$BALOOT_STATE; P=999999$$
CLAIM_GENERATION=$(bash "$A/sup/claim.sh" claim $P khalidWorks $$) && ! bash "$A/sup/claim.sh" claim $P khalidWorks $$ && ok "claim is exclusive" || bad "claim exclusivity"
bash "$A/sup/claim.sh" release $P khalidWorks 1; [ -d "$S/claimlock-$P" ] && ok "foreign release refused" || bad "foreign release removed the lock"
bash "$A/sup/claim.sh" release $P khalidWorks $$ "$CLAIM_GENERATION"; [ ! -d "$S/claimlock-$P" ] && ok "owner release works" || { bad "owner release"; rm -rf "$S/claimlock-$P"; }
# 7. .github approval marker for any open owner-approved PR matches the sha256 format
S=$BALOOT_STATE
for m in "$S"/owner-approved-github-*; do [ -e "$m" ] || continue; pr=${m##*-}; [[ $pr =~ ^[0-9]+$ ]] || continue
  [ "$(gh pr view "$pr" -R "$R" --json state --jq .state 2>/dev/null)" = OPEN ] || continue
  awk 'NR==1 {print $1}' "$m" | grep -E '^[0-9a-f]{64}$' >/dev/null && ok "approval marker #$pr is sha256" || bad "approval marker #$pr is not sha256 (patch-id format no longer accepted)"
done
# lesson 110: every open PR whose title carries a CI-cost task code has its light-gate marker (one decision point)
bash "$(dirname "$0")/light-gate-sync.sh"
_miss=""
for _c in $(ls "$S"/github-ci-only-task-* 2>/dev/null | sed 's/.*github-ci-only-task-//'); do
  for _n in $(gh pr list -R "$R" --state open --limit 200 --json number,title --jq ".[] | select(.title | contains(\"($_c)\")) | .number" 2>/dev/null); do
    [ -e "$S/github-ci-only-$_n" ] || _miss="$_miss $_n"
  done
done
[ -z "$_miss" ] && ok "light-gate markers present for every CI-cost PR" || bad "light-gate marker missing for PR(s):$_miss"
# 8. lessons 36+52: fair order = aged (>180 min) first, then first-labelled, then oldest wait; starved PRs are never overtaken forever
T8=$(mktemp -d); now8=$(date +%s); echo $(( now8 - 100 )) > "$T8/lastclaim-1647"; echo $now8 > "$T8/lastclaim-1659"; echo $(( now8 - 4*3600 )) > "$T8/lastclaim-1700"
o=$(printf '1659 0\n1685 0\n1647 0\n1675 1\n1700 0\n' | S="$T8" bash "$(dirname "$0")/fair-order.sh"); rm -rf "$T8"
[ "$o" = "1700 1675 1647 1659 1685 " ] && ok "fair order with aging (starved PR promoted)" || bad "fair order ($o)"
# 9. lesson 34 (#1659): fix rounds hand the PR body over and apply pr-body-update.md
_prep_text="$PILOT_TEST_ROOT/prep-expanded.sh"
python3 -B "$A/sup/checks/prep_source.py" "$A/prep.sh" > "$_prep_text" || exit 1
grep -q 'pr-body-update.md' "$_prep_text" && grep -q -- '--body-file .autopilot/pr-body-update.md' "$_prep_text" \
  && ok "fix rounds can update the PR body" || bad "fix rounds cannot update the PR body"
# 10. lesson 35: clean-runs runs on non-khalidWorks hosts too
grep -q 'BALOOT_HOST:-khalidWorks}" != khalidWorks ] && \[ -z "$(find "$S/.last-clean"' "$_prep_text" \
  && ok "clean-runs scheduled on sknana" || bad "clean-runs not scheduled on sknana"
# 11. lesson 44: pushes retry network errors only
bash "$(dirname "$0")/test-gpush.sh" >/dev/null 2>&1 && ok "gpush retries network errors only" || bad "gpush retry behaviour"
# 12. lesson 70: supervisor guidance checker blocks my three real guidance mistakes
bash "$(dirname "$0")/test-guidance-check.sh" >/dev/null 2>&1 && ok "guidance-check G1-G4" || bad "guidance-check G1-G4"
# 13. lesson 74: a repeated identical review finding is detected (escalate instead of looping)
bash "$(dirname "$0")/test-block-sig.sh" >/dev/null 2>&1 && ok "repeat-finding signature" || bad "repeat-finding signature"
bash "$A/sup/enforcement-selftest.sh" 2>&1 | tee "${TMPDIR:-/tmp}/baloot-enforcement-selftest-$$.log" && ok "enforcement and isolation offline regressions" || bad "enforcement/isolation regressions (${TMPDIR:-/tmp}/baloot-enforcement-selftest-$$.log)"
echo "selftest: $pass passed, $fail failed"; [ "$fail" = 0 ]
