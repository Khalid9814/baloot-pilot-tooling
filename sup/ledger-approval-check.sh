#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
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
identity="- $ts OWNER chat $KIND pr=#$pr head=$head"
[ "$KIND" != GITHUB-APPROVAL ] || identity="$identity diff=$diff"
# Timestamp is not a unique record identity. Select the complete immutable
# tuple first; duplicates of that same identity still refuse.
lines=$(grep -F -- "$identity " "$L" | grep -E "^- ${ts} OWNER chat ${KIND} ")   # exact identity, optional verified channel marker
[ "$(printf '%s\n' "$lines" | grep -c .)" = 1 ] || { echo "need exactly one $KIND line at $ts" >&2; exit 1; }
# Lesson 225: a non-empty verbatim question shown to the owner is REQUIRED (an answer with no recorded question proves nothing).
q=$(printf '%s\n' "$lines" | grep -oP ' Question: «\K[^»]+(?=» Answer verbatim: «)' | sed -n '1p')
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
ans=$(printf '%s\n' "$lines" | grep -oP 'Answer verbatim: «\K[^»]*(?=»\s*$)' | sed -n '1p')
expected="- $ts OWNER chat $KIND pr=#$pr head=$head"
[ "$KIND" != GITHUB-APPROVAL ] || expected="$expected diff=$diff"
# Validate the optional Telegram marker separately; identifiers stay fixed.
python3 - "$lines" "$expected" "$q" "$ans" <<'PY_HEADER'
import re, sys
line, expected, q, answer = sys.argv[1:]
marker = r'(?: TELEGRAM update_id=[0-9]+ message_id=[1-9][0-9]* from=[1-9][0-9]* raw_sha256=[0-9a-f]{64} question_sha256=[0-9a-f]{64})?'
if not re.fullmatch(re.escape(expected)+marker+re.escape(f' Question: «{q}» Answer verbatim: «{answer}»'),line):
    sys.exit('noncanonical/ambiguous approval fields')
PY_HEADER
[ "$?" = 0 ] || exit 1
# Approval means YES to a positive action, not YES to a stop question.
# These closed question contracts include the pilot-generated question. Free
# prose with identifiers requires a new explicit question; its polarity is unknown.
python3 - "$KIND" "$pr" "$head" "$diff" "$q" "$ts" "$L" "$lines" "$(dirname "$(readlink -f "$0")")" "${OWNER_CHAIN:-/home/khalid/work/codex-tasks/owner-answers.chain.tsv}" <<'PY_QUESTION'
from pathlib import Path
import hashlib
import re
import sys
kind, pr, head, diff, question, stamp, ledger, block, sup, chain = sys.argv[1:]
sys.path.insert(0,sup)
from plan_owner import Owner
from plan_owner import CHAIN
owner=Owner({},lambda:Path(ledger).read_text(),lambda:Path(chain).read_text(),
            expected_head=CHAIN.checkpoint_head(CHAIN.checkpoint_path(chain)))
blocks=[b for _,b in owner.blocks()]
if block not in blocks:sys.exit('selected approval is not a verified OWNER block')
span=next(span for span,b in owner.blocks() if b==block)
owner.block('ledger:'+stamp+'#L'+span.split('-')[0])
h, d = head[:12], diff[:12]
if kind == 'GITHUB-APPROVAL':
    questions = {f'توافق على تعديل .github في #{pr} head={h} diff={d}؟',
                 f'توافق #{pr} head={h} diff={d}؟',
                 f'Approve .github change #{pr} head={h} diff={d}?'}
    prefix = f'توافق على تعديل .github في #{pr}؟ الرأس {h}، بصمة الفرق {d}، الملفات: '
    # github-ask.sh supplies only a numstat path list and totals here.
    files = r'\.github/[A-Za-z0-9_./-]+ \(\+(?:[0-9]+|-)/-(?:[0-9]+|-)\)'
    generated = re.fullmatch(re.escape(prefix) + files + '(?:, ' + files + r')* \(\+[0-9]+/-[0-9]+\)', question)
else:
    questions = {f'تدمج #{pr} head={h}؟', f'Merge #{pr} head={h}?'}
    generated = False
# Preserve these six already issued positive OWNER decisions byte-for-byte.
# This is a finite compatibility set, not a way to admit new prose questions;
# all identifiers, affirmative answers and the complete owner chain still verify.
legacy_positive = {
    '333a806d446407c5eac95df596ac19d4b79eeaa6f3a9fe223e44d20203150c21',  # 2026-11-11T06:14:22Z #1714
    'f0b0a5ba11fa47f1f68a01ebde620b45ee7503a4239877ad7a1a2a9b4fbe25c8',  # 2026-11-11T06:39:51Z #1714
    '569fc5511a3ba5fd98e62f8887ea1cf392da5b4471c64369a2261bb4613a8a90',  # 2026-11-11T07:56:36Z #1717
    '6afbd89aaf2bd048feef5276c2b3f9f7c65397ae692ecfd0b413a7591bb5d28a',  # 2026-11-11T19:10:13Z #1727
    '4d7dcd4dcff52c734b88b1650588eb60c16f96957037eb6d6848520717cce470',  # 2026-11-11T20:48:55Z #1727
    '80e9a50cbb5d03834fedad3927515951b39dcd97d5f0b123444a5320a458544b',  # 2026-11-11T22:55:47Z #1727
}
if question not in questions and not generated and hashlib.sha256(block.encode()).hexdigest() not in legacy_positive:
    sys.exit('question is not a canonical positive-action approval')
# Same-tuple later answers supersede the selected receipt, including refusals
# and conditional answers. Do not search for the latest affirmative only.
fields = f'{kind} pr=#{pr} head={head}'
if kind == 'GITHUB-APPROVAL':
    fields += f' diff={diff}'
pattern = re.compile(r'^- (20[0-9TZ:-]+) OWNER chat ' + re.escape(fields) + r'(?=\s|$)')
for later in blocks[blocks.index(block)+1:]:
    if pattern.match(later):
        sys.exit('owner decision superseded by later same-tuple answer')
PY_QUESTION
[ "$?" = 0 ] || exit 1
# Every caller inherits the same full-chain and exact-block verification.
python3 "$(dirname "$(readlink -f "$0")")/owner-ledger-chain.py" verify \
  --ledger "$L" --chain "${OWNER_CHAIN:-/home/khalid/work/codex-tasks/owner-answers.chain.tsv}" \
  --plan "${OWNER_CHAIN_PLAN:-/home/khalid/work/codex-tasks/master-plan-v53.json}" \
  --checkpoint "${OWNER_CHAIN_CHECKPOINT:-${OWNER_CHAIN:-/home/khalid/work/codex-tasks/owner-answers.chain.tsv}.checkpoint.json}" \
  --block "$lines" >/dev/null || exit 1
# Lesson 222: a question mark anywhere in the answer («نعم؟») is a question, not an approval.
case "$ans" in *"?"*|*"؟"*) echo "answer contains a question mark: «$ans»" >&2; exit 1 ;; esac
norm=$(printf '%s' "$ans" | sed -E 's/[[:space:][:punct:]،؟]+/ /g; s/^ +| +$//g')
case "$norm" in "نعم"|"موافق"|"أوافق"|"اوافق"|"اعتمد"|"اعتمده"|"اعتمدها"|"نعم اعتمده"|"نعم موافق"|"نعم أوافق"|"نعم اوافق"|"موافق ادمج"|"ادمج"|"نعم ادمج"|"yes"|"approve"|"approved") exit 0 ;;
  *) echo "answer is not an unambiguous affirmative: «$ans»" >&2; exit 1 ;; esac
