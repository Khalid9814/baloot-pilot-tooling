#!/usr/bin/env bash
# Lesson 337: the ONLY way to record an owner chat answer. It appends the ledger line and chains it in one locked
# step, so an OWNER line can never be left unchained (the 2026-11-11 22:49Z chain-verify CRIT came from two
# appends without the chain step).
# usage: sup/owner-record.sh <KEY> "<question>" "<answer verbatim>"
set -euo pipefail
[ $# -eq 3 ] || { echo "usage: $0 KEY QUESTION ANSWER" >&2; exit 2; }
D=$(cd "$(dirname "$0")/.." && pwd)
L=/home/khalid/work/codex-tasks/claude-ledger.md
C=/home/khalid/work/codex-tasks/owner-answers.chain.tsv
exec 9> "$L.owner-record.lock"; flock -w 120 9
python3 "$D/sup/owner-ledger-chain.py" verify > /dev/null || { echo "chain does not verify before append; fix it first" >&2; exit 1; }
ts=$(date -u +%FT%TZ)
printf -- '- %s OWNER chat %s Question: «%s» Answer verbatim: «%s»\n' "$ts" "$1" "$2" "$3" >> "$L"
n=$(wc -l < "$L")
python3 "$D/sup/owner-ledger-chain.py" append --line "$n" --timestamp "$ts" --expected-head "$(tail -1 "$C" | cut -f4)"
python3 "$D/sup/owner-ledger-chain.py" verify > /dev/null
echo "recorded line $n ($1) at $ts"
