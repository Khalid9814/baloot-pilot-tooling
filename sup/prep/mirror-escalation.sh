mirror_esc() {
  local p=$1 _mirror_recorded='' _remote_digest=''
  local _mirror_result='' _mirror_delivered='' _notes='-' _frame='' _receipt='' _publish_status=0
  # Deliberate global: select-work.sh reads this incident after mirror_esc returns.
  MIRROR_INCIDENT=''
  if [ -f "$D/sup/claim_outcomes/__init__.py" ]; then
    MIRROR_INCIDENT=$(python3 -B "$D/sup/claim_outcomes/__init__.py" new-incident 2>/dev/null) || MIRROR_INCIDENT=''
    MIRROR_INCIDENT=$(printf '%s' "$MIRROR_INCIDENT" | jq -er . 2>/dev/null) || MIRROR_INCIDENT=''
  fi
  [ "${BALOOT_HOST:-khalidWorks}" = sknana ] || return 0
  [[ "$p" =~ ^[1-9][0-9]*$ ]] || return 1
  # Primary evidence travels with its producer identity through the evidence
  # publisher/state sync. Escalation prose must never overwrite that pair.
  if [ -n "$MIRROR_INCIDENT" ]; then
    if python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
      "$MIRROR_INCIDENT" record - pending >/dev/null 2>&1; then
      _mirror_recorded=1
    fi
  fi
  if [ ! -f "$D/sup/claim_outcomes/__init__.py" ] || \
    [ ! -f "$D/sup/claim_outcomes/mirror_generation.py" ] || \
    [ -z "$_mirror_recorded" ]; then
    if [ -s "$S/repair-notes-$p.md" ]; then
      $KW_SSH "t=\$(mktemp '$KW_S/.repair-notes-$p.XXXXXX') && cat > \
        \"\$t\" && mv -fT \"\$t\" '$KW_S/repair-notes-$p.md'" \
        < "$S/repair-notes-$p.md" || return 1
    fi
    $KW_SSH "t=\$(mktemp '$KW_S/.ESCALATE-$p.XXXXXX') && cat > \
      \"\$t\" && mv -fT \"\$t\" '$KW_S/ESCALATE-$p'" \
      < "$S/ESCALATE-$p" || return 1
    if [ -n "$MIRROR_INCIDENT" ] && [ "$_mirror_recorded" = 1 ]; then
      _remote_digest=$($KW_SSH "sha256sum '$KW_S/ESCALATE-$p' 2>/dev/null | cut -d' ' -f1" \
        2>/dev/null) || _remote_digest=''
      _mirror_result=$(python3 -B "$D/sup/claim_outcomes/__init__.py" mirror-check \
        "$S" "$p" "$MIRROR_INCIDENT" "$_remote_digest" 2>/dev/null) || _mirror_result=''
      _mirror_delivered=$(printf '%s' "$_mirror_result" | python3 -c '
import json
import sys
print("yes" if json.load(sys.stdin).get("delivered") else "no")
' 2>/dev/null) || _mirror_delivered='no'
      if [ "$_mirror_delivered" = yes ]; then
        python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
          "$MIRROR_INCIDENT" record - delivered >/dev/null 2>&1 || true
      fi
    fi
    return 0
  fi
  [ -s "$S/repair-notes-$p.md" ] && _notes="$S/repair-notes-$p.md"
  _frame=$(mktemp) || return 1
  _receipt=$(mktemp) || { rm -f "$_frame"; return 1; }
  if ! python3 -B "$D/sup/claim_outcomes/__init__.py" mirror-payload \
    "$S/ESCALATE-$p" "$_notes" > "$_frame" 2>/dev/null; then
    rm -f "$_frame" "$_receipt"
    return 1
  fi
  if [ -n "$MIRROR_INCIDENT" ] && [ "$_mirror_recorded" = 1 ]; then
    _mirror_result=$($KW_SSH "f='${KW_S%/baloot-state}/sup/claim_outcomes/__init__.py'; \
      [ -f \"\$f\" ] || exit 127; grep -Fq mirror-publish \"\$f\" || exit 127; \
      exec python3 -B \"\$f\" mirror-publish '$KW_S' '$p' '$MIRROR_INCIDENT'" \
      < "$_frame") || _publish_status=$?
  fi
  if [ "$_publish_status" -ne 0 ] && [ "$_publish_status" -ne 127 ]; then
    rm -f "$_frame" "$_receipt"
    return 1
  fi
  if [ "$_publish_status" -eq 127 ]; then
    rm -f "$_frame" "$_receipt"
    if [ -s "$S/repair-notes-$p.md" ]; then
      $KW_SSH "t=\$(mktemp '$KW_S/.repair-notes-$p.XXXXXX') && cat > \
        \"\$t\" && mv -fT \"\$t\" '$KW_S/repair-notes-$p.md'" \
        < "$S/repair-notes-$p.md" || return 1
    fi
    $KW_SSH "t=\$(mktemp '$KW_S/.ESCALATE-$p.XXXXXX') && cat > \
      \"\$t\" && mv -fT \"\$t\" '$KW_S/ESCALATE-$p'" \
      < "$S/ESCALATE-$p" || return 1
    if [ -n "$MIRROR_INCIDENT" ] && [ "$_mirror_recorded" = 1 ]; then
    _remote_digest=$($KW_SSH "sha256sum '$KW_S/ESCALATE-$p' 2>/dev/null | cut -d' ' -f1" \
      2>/dev/null) || _remote_digest=''
    _mirror_result=$(python3 -B "$D/sup/claim_outcomes/__init__.py" mirror-check \
      "$S" "$p" "$MIRROR_INCIDENT" "$_remote_digest" 2>/dev/null) || _mirror_result=''
    _mirror_delivered=$(printf '%s' "$_mirror_result" | python3 -c '
import json
import sys
print("yes" if json.load(sys.stdin).get("delivered") else "no")
' 2>/dev/null) || _mirror_delivered='no'
    if [ "$_mirror_delivered" = yes ]; then
      python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
        "$MIRROR_INCIDENT" record - delivered >/dev/null 2>&1 || true
    fi
    fi
    return 0
  fi
  _remote_digest=$(python3 -B - "$D/sup/claim_outcomes/__init__.py" "$p" "$MIRROR_INCIDENT" \
    "$S/ESCALATE-$p" "$_notes" <<'PYMIRROR'
import sys
sys.path.insert(0, str(__import__('pathlib').Path(sys.argv[1]).resolve().parents[2]))
from sup.claim_outcomes.mirror_generation import generation_id, _read, _digest
from pathlib import Path
p, incident, marker, notes = sys.argv[2:]
notes_path = None if notes == '-' else notes
marker_raw = _read(marker, 262144)
notes_raw = _read(notes_path, 262144) if notes_path else None
if notes_raw == b'': notes_raw = None
print(generation_id(p, incident, marker, notes_path))
print(len(marker_raw))
print(_digest(marker_raw))
print('null' if notes_raw is None else len(notes_raw))
print('null' if notes_raw is None else _digest(notes_raw))
PYMIRROR
  ) || { rm -f "$_frame" "$_receipt"; return 1; }
  printf '%s\n' "$_mirror_result" > "$_receipt"
  mapfile -t _expected <<< "$_remote_digest"
  _mirror_delivered=$(python3 -B "$D/sup/claim_outcomes/__init__.py" mirror-receipt-check \
    "$p" "$MIRROR_INCIDENT" "${_expected[0]}" "${_expected[1]}" "${_expected[2]}" \
    "${_expected[3]}" "${_expected[4]}" \
    --stdin < "$_receipt" 2>/dev/null) || _mirror_delivered=''
  if printf '%s' "$_mirror_delivered" | jq -e '.valid == true' >/dev/null 2>&1; then
    python3 -B "$D/sup/claim_outcomes/__init__.py" "$S" "$p" mirror \
      "$MIRROR_INCIDENT" record - delivered >/dev/null 2>&1 || true
  else
    rm -f "$_frame" "$_receipt"
    return 1
  fi
  rm -f "$_frame" "$_receipt"
}
