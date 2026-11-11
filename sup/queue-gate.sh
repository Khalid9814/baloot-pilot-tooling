#!/bin/bash
# Lessons 158 + 161 (owner 2026-11-10 «الطيار يحتاج صقل اكثر» -> «ابدا فيها كلها»): the ONE extra decision every queue reader asks before
# releasing a supervisor packet (priority-queue and dedicated-queue). Exit 0 = releasable now; exit 1 = keep queued (reason on stdout).
#  158: the packet must carry a dry-run receipt: baloot-state/packet-ok/<normalized sha256> written by sup/packet-dryrun.sh on SCOPE_OK
#       or by sup/accept-packet.sh (explicit, logged supervisor override). Normalization drops pilot-added REQUEUED:/GATE-MERGED: lines.
#  161: overlap pre-check: the packet's EXPECTED_FILES paths are checked with overlapcheck.py (--self-task CODE) BEFORE a Codex run;
#       a CONFLICT adds the conflicting open PRs to GATE-MERGED: and keeps the packet queued (no wasted round).
set -uo pipefail
pk=$1; S=/home/khalid/work/baloot-autopilot3/baloot-state; D=/home/khalid/work/baloot-autopilot3
h=$(bash "$D/sup/packet-hash.sh" "$pk")
if [ ! -e "$S/packet-ok/$h" ]; then
  echo "no dry-run receipt for $(basename "$pk") ($h); run sup/packet-dryrun.sh or sup/accept-packet.sh"
  mkdir -p "$S/packet-noreceipt"; [ -e "$S/packet-noreceipt/$h" ] || { touch "$S/packet-noreceipt/$h"; echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") held: no dry-run receipt (lesson 158)" >> "$D/baloot-log.txt"; }
  exit 1
fi
# Owner 2026-11-11 DAILY-POLISH F3: a verifier slice (EXPECTED_FILES under scripts/verify-*, scripts/move-identity/ or with "verifier" in
# the path) stays queued unless its REQUIRED PROPERTIES state a closed-world classification AND a generated/exhaustive negative test.
vs=$(/usr/bin/python3 "$D/sup/verifier-slice-check.py" "$pk" 2>&1); vrc=$?
if [ "$vrc" != 0 ]; then
  echo "$vs"
  mkdir -p "$S/packet-verifierheld"
  [ -e "$S/packet-verifierheld/$h" ] || { touch "$S/packet-verifierheld/$h"; echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") held: $vs" >> "$D/baloot-log.txt"
    [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || systemd-run --user --collect --quiet bash "$D/sup/wake-supervisor.sh" "f3-$h" "Packet $(basename "$pk") held by the verifier-slice rule (DAILY-POLISH F3): ${vs//\'/}. State both properties in its REQUIRED PROPERTIES, then re-run sup/packet-dryrun.sh." > /dev/null 2>&1 || true; }
  exit 1
fi
# F3 exemption (VERIFIER-SCOPE: refactor-only ...) is logged once per packet hash.
case "$vs" in EXEMPT*) mkdir -p "$S/packet-verifierexempt"; [ -e "$S/packet-verifierexempt/$h" ] || { touch "$S/packet-verifierexempt/$h"; echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") $vs (DAILY-POLISH F3 exemption)" >> "$D/baloot-log.txt"; } ;; esac
code=$(grep -m1 '^TASK_CODE:' "$pk" | sed 's/^TASK_CODE:[[:space:]]*//' | tr -cd 'A-Za-z0-9._-')
paths=$(awk '/^EXPECTED_FILES:/{on=1} on && /^[A-Z][A-Z_ -]*:/ && !/^EXPECTED_FILES:/{exit} on' "$pk" \
        | grep -oE '[A-Za-z0-9_.-]+(/[A-Za-z0-9_.*-]+)+\.(ts|mts|cts|mjs|cjs|js|json|yml|yaml|md|sh|py|dart|toml|txt)' | grep -v '\*' | sort -u)
[ -n "$paths" ] || exit 0
out=$(cd /home/khalid/work/baloot-platform && timeout 120 /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task "$code" $paths 2>&1); rc=$?
if [ "$rc" = 3 ] || echo "$out" | grep -q '^RESULT: CONFLICT'; then
  prs=$(echo "$out" | grep -oE 'open PR #[0-9]+' | grep -oE '[0-9]+' | sort -u | tr '\n' ' ')
  if [ -n "$prs" ]; then
    old=$(grep -m1 '^GATE-MERGED:' "$pk" | sed 's/^GATE-MERGED://')
    all=$(echo "$old $prs" | tr ' ' '\n' | grep -E '^[0-9]+$' | sort -un | tr '\n' ' ')
    { head -1 "$pk"; echo "GATE-MERGED: $all"; tail -n +2 "$pk" | grep -v '^GATE-MERGED:'; } > "$pk.tmp" && mv "$pk.tmp" "$pk"
    echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") ($code) overlaps open PR(s) $prs: waits for them (lesson 161), no Codex run" >> "$D/baloot-log.txt"
  fi
  echo "overlap with open PR(s): $prs"; exit 1
fi
exit 0
