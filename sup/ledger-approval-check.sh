#!/bin/bash
# Lesson 218: the ONLY parser of an owner .github approval line in codex-tasks/claude-ledger.md (used by approve-github.sh at record
# time and by mergegate.sh at merge time). The supervisor writes exactly ONE line per approval, in fixed fields:
#   - <UTC ts> OWNER chat GITHUB-APPROVAL pr=#<n> head=<40-hex> diff=<64-hex> Question: «...» Answer verbatim: «...»
# Identifiers are read ONLY from the fixed fields (never from the question text), and the verbatim answer must be an unambiguous
# affirmative (whole answer is one of the listed words, optional punctuation); anything else (refusal, condition, question) fails.
# Usage: ledger-approval-check.sh <pr> <full-head> <diff-sha256> <ts>   exit 0 = valid approval
set -uo pipefail
# Lesson 221: MERGE-APPROVAL mode for owner-merge items (held governance/rules paths):
#   ledger-approval-check.sh --merge <pr> <full-head> <ts>   line: - <ts> OWNER chat MERGE-APPROVAL pr=#<n> head=<40hex> Question: «…» Answer verbatim: «…»
KIND=GITHUB-APPROVAL
if [ "${1:-}" = --merge ]; then KIND=MERGE-APPROVAL; shift; set -- "$1" "$2" "$(printf '0%.0s' {1..64})" "$3"; fi
pr=$1; head=$2; diff=$3; ts=$4; L=${LEDGER:-/home/khalid/work/codex-tasks/claude-ledger.md}
[[ "$head" =~ ^[0-9a-f]{40}$ && "$diff" =~ ^[0-9a-f]{64}$ && "$ts" =~ ^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$ ]] || { echo "bad arguments" >&2; exit 2; }
lines=$(grep -F -- "- $ts OWNER chat $KIND " "$L" | grep -E "^- ${ts} OWNER chat ${KIND} ")   # lesson 219: anchored at line start
[ "$(printf '%s\n' "$lines" | grep -c .)" = 1 ] || { echo "need exactly one $KIND line at $ts" >&2; exit 1; }
# Lesson 225: a non-empty verbatim question shown to the owner is REQUIRED (an answer with no recorded question proves nothing).
q=$(printf '%s\n' "$lines" | grep -oP ' Question: «\K[^»]+(?=» Answer verbatim: «)' | head -1)
[ -n "$(printf '%s' "$q" | tr -d '[:space:]')" ] || { echo "no non-empty Question: «…» before the answer" >&2; exit 1; }
# Lesson 229: the question shown to the owner must itself name what is approved: "#<pr>" (exact) and the first 12 hex of the head,
# and for GITHUB-APPROVAL also the first 12 hex of the .github diff sha256 (an unrelated question such as "coffee?" proves nothing).
printf '%s' "$q" | grep -qE "#${pr}([^0-9]|$)" || { echo "question does not name #$pr" >&2; exit 1; }
printf '%s' "$q" | grep -qF "${head:0:12}" || { echo "question does not name head ${head:0:12}" >&2; exit 1; }
if [ "${KIND:-GITHUB-APPROVAL}" = GITHUB-APPROVAL ]; then printf '%s' "$q" | grep -qF "${diff:0:12}" || { echo "question does not name diff ${diff:0:12}" >&2; exit 1; }; fi
hdr="${lines%% Question: «*} "   # trailing space keeps the (?= ) lookahead valid for the last field; identifiers only from the fixed fields BEFORE the question text
f() { printf '%s\n' "$hdr" | grep -oP "$1" | head -1; }
[ "$(f ' pr=#\K[0-9]+(?= )')" = "$pr" ] || { echo "pr field != #$pr" >&2; exit 1; }
[ "$(f ' head=\K[0-9a-f]{40}(?= )')" = "$head" ] || { echo "head field != $head" >&2; exit 1; }
if [ "$KIND" = GITHUB-APPROVAL ]; then [ "$(f ' diff=\K[0-9a-f]{64}(?= )')" = "$diff" ] || { echo "diff field != $diff" >&2; exit 1; }; fi
ans=$(printf '%s\n' "$lines" | grep -oP 'Answer verbatim: «\K[^»]*(?=»\s*$)' | head -1)
expected="- $ts OWNER chat $KIND pr=#$pr head=$head"
[ "$KIND" != GITHUB-APPROVAL ] || expected="$expected diff=$diff"
[ "$lines" = "$expected Question: «$q» Answer verbatim: «$ans»" ] || { echo "noncanonical/ambiguous approval fields" >&2; exit 1; }
# Every caller inherits the same full-chain and exact-block verification.
python3 "$(dirname "$(readlink -f "$0")")/owner-ledger-chain.py" verify \
  --ledger "$L" --chain "${OWNER_CHAIN:-/home/khalid/work/codex-tasks/owner-answers.chain.tsv}" \
  --plan "${OWNER_CHAIN_PLAN:-/home/khalid/work/codex-tasks/master-plan-v53.json}" \
  --block "$lines" >/dev/null || exit 1
# Lesson 222: a question mark anywhere in the answer («نعم؟») is a question, not an approval.
case "$ans" in *"?"*|*"؟"*) echo "answer contains a question mark: «$ans»" >&2; exit 1 ;; esac
norm=$(printf '%s' "$ans" | sed -E 's/[[:space:][:punct:]،؟]+/ /g; s/^ +| +$//g')
case "$norm" in "نعم"|"موافق"|"أوافق"|"اوافق"|"اعتمد"|"اعتمده"|"اعتمدها"|"نعم اعتمده"|"نعم موافق"|"نعم أوافق"|"نعم اوافق"|"موافق ادمج"|"ادمج"|"نعم ادمج"|"yes"|"approve"|"approved") exit 0 ;;
  *) echo "answer is not an unambiguous affirmative: «$ans»" >&2; exit 1 ;; esac
