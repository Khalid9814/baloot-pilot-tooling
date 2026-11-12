#!/usr/bin/env bash
# Lesson 337: the ONLY way to record an owner chat answer. It appends the ledger line and chains it in one locked
# step, so an OWNER line can never be left unchained (the 2026-11-11 22:49Z chain-verify CRIT came from two
# appends without the chain step).
# usage: sup/owner-record.sh <KEY> "<question>" "<answer verbatim>"
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 KEY QUESTION ANSWER" >&2; exit 2; }
# Lesson 339: nested guillemets break the single ledger parser (sup/ledger-approval-check.sh); store them as plain quotes.
q=${2//«/\"}; q=${q//»/\"}; a=$3; case "$a" in *«*|*»*) echo "answer contains guillemets; record it verbatim by hand after review" >&2; exit 2;; esac; set -- "$1" "$q" "$a"
D=$(cd "$(dirname "$0")/.." && pwd)
L=${LEDGER:-/home/khalid/work/codex-tasks/claude-ledger.md}
C=${OWNER_CHAIN:-/home/khalid/work/codex-tasks/owner-answers.chain.tsv}
# Lesson 339: a GITHUB-APPROVAL question must name #pr, head[:12] and diff[:12] (sup/ledger-approval-check.sh); check BEFORE appending.
if [[ "$1" =~ ^GITHUB-APPROVAL\ pr=#([0-9]+)\ head=([0-9a-f]{40})\ diff=([0-9a-f]{64})$ ]]; then
  for need in "#${BASH_REMATCH[1]}" "${BASH_REMATCH[2]:0:12}" "${BASH_REMATCH[3]:0:12}"; do
    case "$2" in *"$need"*) ;; *) echo "question does not name $need; quote the question as shown (with #pr, head, diff)" >&2; exit 2;; esac; done; fi
exec 9> "$L.owner-record.lock"; flock -w 120 9
python3 "$D/sup/owner-ledger-chain.py" verify > /dev/null || { echo "chain does not verify before append; fix it first" >&2; exit 1; }
ts=$(date -u +%FT%TZ)
# Retain the header position BEFORE writing any multiline question or answer.
n=$(python3 - "$L" <<'PY_LINE'
from pathlib import Path
import sys
data=Path(sys.argv[1]).read_bytes()
if data and not data.endswith(b'\n'):
    sys.exit('ledger must end with a newline before appending')
print(data.count(b'\n')+1)
PY_LINE
)
printf -- '- %s OWNER chat %s Question: «%s» Answer verbatim: «%s»\n' "$ts" "$1" "$2" "$3" >> "$L"
python3 "$D/sup/owner-ledger-chain.py" append --line "$n" --timestamp "$ts" --expected-head "$(tail -1 "$C" | cut -f4)"
python3 "$D/sup/owner-ledger-chain.py" verify > /dev/null
echo "recorded line $n ($1) at $ts"
