#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lessons 158 + 161 (owner 2026-11-10 «الطيار يحتاج صقل اكثر» -> «ابدا فيها كلها»): the ONE extra decision every queue reader asks before
# releasing a supervisor packet (priority-queue and dedicated-queue). Exit 0 = releasable now; exit 1 = keep queued (reason on stdout).
#  158: the packet must carry a dry-run receipt: baloot-state/packet-ok/<normalized sha256> written by sup/packet-dryrun.sh on SCOPE_OK
#       or by sup/accept-packet.sh (explicit, logged supervisor override). Normalization drops pilot-added REQUEUED:/GATE-MERGED: lines.
#  161: overlap pre-check: the packet's EXPECTED_FILES paths are checked with overlapcheck.py (--self-task CODE) BEFORE a Codex run;
#       a CONFLICT adds the conflicting open PRs to GATE-MERGED: and keeps the packet queued (no wasted round).
set -uo pipefail
pk=$1; publish_pk=$1; S=/home/khalid/work/baloot-autopilot3/baloot-state; D=/home/khalid/work/baloot-autopilot3
h=$(bash "$D/sup/packet-hash.sh" "$pk") || { echo 'packet hashing failed; keep queued' >&2; exit 1; }
[[ "$h" =~ ^[0-9a-f]{64}$ ]] || { echo 'invalid packet hash; keep queued' >&2; exit 1; }
# Evaluate only a verified envelope. Packet receipt still binds original bytes.
if grep -q '^PILOT_RETRY:' "$pk"; then
  effective=$(mktemp "$S/.effective-retry.XXXXXX") || exit 1
  python3 "$D/sup/packet_retry.py" effective "$S" "$pk" > "$effective" || { rm -f "$effective"; exit 1; }
  trap 'rm -f "$effective"' EXIT
  pk=$effective
fi
receipt="$S/packet-ok/$h"
if [ ! -f "$receipt" ] || [ -L "$receipt" ] || [ "$(wc -l < "$receipt")" != 1 ] || ! grep -qE '^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z (dry run SCOPE_OK|ACCEPTED \(supervisor override\) .+)$' "$receipt"; then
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
    [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || systemd-run --user --collect --quiet /usr/bin/python3 -B "$D/sup/run-landed.py" sup/wake-supervisor.sh "f3-$h" "Packet $(basename "$pk") held by the verifier-slice rule (DAILY-POLISH F3): ${vs//\'/}. State both properties in its REQUIRED PROPERTIES, then re-run sup/packet-dryrun.sh." > /dev/null 2>&1 || true; }
  exit 1
fi
# F3 exemption (VERIFIER-SCOPE: refactor-only ...) is logged once per packet hash.
case "$vs" in EXEMPT*) mkdir -p "$S/packet-verifierexempt"; [ -e "$S/packet-verifierexempt/$h" ] || { touch "$S/packet-verifierexempt/$h"; echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") $vs (DAILY-POLISH F3 exemption)" >> "$D/baloot-log.txt"; } ;; esac
code=$(grep -m1 '^TASK_CODE:' "$pk" | sed 's/^TASK_CODE:[[:space:]]*//' | tr -cd 'A-Za-z0-9._-')
# Reuse the packet scope reader used by author checks; pass exact arguments as
# an array. Overlapcheck accepts exact paths, so patterns need scope resolution.
paths=$(/usr/bin/python3 - "$D/sup" "$pk" <<'PY_SCOPE'
import json
from pathlib import Path, PurePosixPath
import re
import sys
sys.path.insert(0, sys.argv[1])
from nochange_preflight import packet_paths
text = Path(sys.argv[2]).read_text()
# A field ends at either the next canonical field or a Markdown section.
# Count declarations independently so a later section cannot hide duplicates.
headers = list(re.finditer(r'^EXPECTED_FILES:', text, re.M))
if len(headers) != 1:
    sys.exit('scope unavailable: need one EXPECTED_FILES section')
tail = text[headers[0].end():]
boundary = re.search(r'\n(?=[A-Z][A-Z_ ]*:|#{1,6}\s)', tail)
section = tail[:boundary.start() if boundary else len(tail)].strip()
if section.startswith('['):
    paths = json.loads(section)
else:
    paths = packet_paths('EXPECTED_FILES: ' + section)
if (not isinstance(paths, list) or not paths or
        any(not isinstance(p, str) or not p or p.startswith('-') or
            PurePosixPath(p).is_absolute() or str(PurePosixPath(p)) != p or
            '..' in PurePosixPath(p).parts or
            any(c.isspace() or c in '*?[]`\\' for c in p) for p in paths) or
        len(set(paths)) != len(paths)):
    sys.exit('scope unavailable: need nonempty unique exact repository paths')
print('\n'.join(paths))
PY_SCOPE
) || { echo "packet scope unavailable; keep queued"; exit 1; }
mapfile -t scope_paths <<< "$paths"
out=$(cd /home/khalid/work/baloot-platform && timeout 120 /usr/bin/python3 /home/khalid/work/codex-tasks/devtools/overlapcheck.py --self-task "$code" "${scope_paths[@]}" 2>&1); rc=$?
if [ "$rc" = 3 ] || echo "$out" | grep -q '^RESULT: CONFLICT'; then
  prs=$(echo "$out" | grep -oE 'open PR #[0-9]+' | grep -oE '[0-9]+' | sort -u | tr '\n' ' ')
  if [ -n "$prs" ]; then
    old=$(grep -m1 '^GATE-MERGED:' "$pk" | sed 's/^GATE-MERGED://')
    all=$(echo "$old $prs" | tr ' ' '\n' | grep -E '^[0-9]+$' | sort -un | tr '\n' ' ')
    { head -1 "$publish_pk"; echo "GATE-MERGED: $all"; tail -n +2 "$publish_pk" | grep -v '^GATE-MERGED:'; } > "$publish_pk.tmp" && mv "$publish_pk.tmp" "$publish_pk"
    echo "$(date -u +%FT%TZ) [queue-gate] $(basename "$pk") ($code) overlaps open PR(s) $prs: waits for them (lesson 161), no Codex run" >> "$D/baloot-log.txt"
  fi
  echo "overlap with open PR(s): $prs"; exit 1
fi
if [ "$rc" != 0 ] || [ "$(printf '%s\n' "$out" | grep -c '^RESULT:')" != 1 ] || ! printf '%s\n' "$out" | grep -qE '^RESULT: CLEAR( \(|$)'; then
  printf 'overlap observation unavailable (rc=%s); keep queued: %s\n' "$rc" "$out"
  exit 1
fi
exit 0
