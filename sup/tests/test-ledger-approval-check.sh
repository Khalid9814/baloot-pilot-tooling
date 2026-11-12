#!/bin/bash
# Lessons 221/222/225/229 regression for sup/ledger-approval-check.sh (run after any edit). Exit 0 = all expectations met.
set -u; cd "$(dirname "$0")/../.."; TD=$(mktemp -d); TL=$TD/raw; trap 'rm -rf "$TD"' EXIT
H=$(printf 'a%.0s' {1..40}); C=$(printf 'c%.0s' {1..40}); D=$(printf 'b%.0s' {1..64}); h12=${H:0:12}; d12=${D:0:12}
QG="توافق على تعديل .github في #1800 head=$h12 diff=$d12؟"; QM="تدمج #1800 head=$h12؟"
cat > "$TL" <<L
- 2026-11-11T02:00:00Z OWNER chat MERGE-APPROVAL pr=#1800 head=$H Question: «$QM» Answer verbatim: «نعم ادمج»
- 2026-11-11T02:01:00Z OWNER chat MERGE-APPROVAL pr=#1800 head=$H Question: «$QM» Answer verbatim: «لا»
- 2026-11-11T02:02:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «$QG» Answer verbatim: «نعم أوافق»
- 2026-11-11T02:03:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «$QG» Answer verbatim: «نعم بس بعدين»
- 2026-11-11T02:05:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «$QG» Answer verbatim: «نعم؟»
- 2026-11-11T02:06:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Answer verbatim: «نعم»
- 2026-11-11T02:07:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «  » Answer verbatim: «نعم»
- 2026-11-11T02:08:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «تحب القهوة؟» Answer verbatim: «نعم»
- 2026-11-11T02:09:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «توافق على #1801 head=$h12 diff=$d12؟» Answer verbatim: «نعم»
- 2026-11-11T02:10:00Z OWNER chat MERGE-APPROVAL pr=#1800 head=$H Question: «تدمج #1800؟» Answer verbatim: «نعم»
x - 2026-11-11T02:04:00Z OWNER chat GITHUB-APPROVAL pr=#1800 head=$H diff=$D Question: «$QG» Answer verbatim: «نعم»
- 2026-11-11T02:11:00Z OWNER chat MERGE-APPROVAL pr=#1802 head=$H Question: «تدمج #1802 head=$h12؟» Answer verbatim: «نعم ادمج»
- 2026-11-11T02:12:00Z OWNER chat GITHUB-APPROVAL pr=#1802 head=$H diff=$D Question: «توافق على تعديل .github في #1802 head=$h12 diff=$d12؟» Answer verbatim: «نعم أوافق»
L
python3 -m sup.tests.owner_fixture "$TD" "$TL" || exit 1
TL=$TD/ledger; export OWNER_CHAIN=$TD/chain.tsv OWNER_CHAIN_PLAN=$TD/plan.json
# F141: later same-tuple refusals revoke earlier approvals. Positive
# receipts are covered separately by test_audit8_b8_admission.OwnerQuestion.
fail=0; n=0; t(){ want=$1; shift; n=$((n+1)); LEDGER=$TL bash sup/ledger-approval-check.sh "$@" >/dev/null 2>&1; got=$?; [ "$got" = "$want" ] || { echo "FAIL want=$want got=$got: $*"; fail=1; }; }
t 1 --merge 1800 $H 2026-11-11T02:00:00Z; t 1 --merge 1800 $H 2026-11-11T02:01:00Z; t 1 --merge 1801 $C 2026-11-11T02:00:00Z; t 1 --merge 1800 $H 2026-11-11T02:02:00Z
t 1 1800 $H $D 2026-11-11T02:02:00Z; t 1 1800 $H $D 2026-11-11T02:03:00Z; t 1 1800 $H $D 2026-11-11T02:00:00Z; t 1 180 $H $D 2026-11-11T02:02:00Z; t 1 1800 $C $D 2026-11-11T02:02:00Z
t 1 1800 $H $D 2026-11-11T02:04:00Z   # not anchored
t 1 1800 $H $D 2026-11-11T02:05:00Z   # «نعم؟» (222)
t 1 1800 $H $D 2026-11-11T02:06:00Z   # no Question (225)
t 1 1800 $H $D 2026-11-11T02:07:00Z   # empty Question (225)
t 1 1800 $H $D 2026-11-11T02:08:00Z   # unrelated question (229)
t 1 1800 $H $D 2026-11-11T02:09:00Z   # question names another PR (229)
t 1 --merge 1800 $H 2026-11-11T02:10:00Z   # merge question without head (229)
t 0 --merge 1802 $H 2026-11-11T02:11:00Z
t 0 1802 $H $D 2026-11-11T02:12:00Z
[ $fail = 0 ] && echo "ledger-approval-check: all $n cases OK"; exit $fail
