# Local helpers carry typed slot generation, never PR-number-only ownership.
slot_accounting() {
  python3 -B "$D/sup/task_close/accounting.py" "$@"
}
slot_owned_generation() { # PR, optional exact run
  local value
  value=$(slot_accounting slot-status "$S" "$@") || return 1
  SLOT_GENERATION=$(printf '%s\n' "$value" | jq -er '.generation | select(test("^[0-9a-f]{32}$"))')
}
slot_marker_write() { slot_accounting marker-write "$S" "$pr" "${SLOT_GENERATION:-}" "$1" "$2" >/dev/null; }
slot_marker_drop() { slot_accounting marker-drop "$S" "$pr" "${SLOT_GENERATION:-}" "$1" >/dev/null; }
slot_owned_retire() { # PR; capture exact typed generation if this caller has none
  local wanted=${1:-$pr} generation=${SLOT_GENERATION:-} value
  if [ -z "$generation" ]; then
    value=$(slot_accounting slot-status "$S" "$wanted") || return 1
    generation=$(printf '%s\n' "$value" | jq -er '.generation') || return 1
  fi
  slot_accounting slot-retire "$S" "$wanted" "$generation" >/dev/null
}
# Persist the typed eligible task/slot identity BEFORE the SHA-bound PUT.
slot_merge_intent() { # pr, exact head; caller already owns the lifecycle mutex
  slot_accounting merge-intent "$S" "$1" "${SLOT_GENERATION:-}" "$2" "$R" --locked >/dev/null
}
slot_merge_record() { # authoritative merge SHA, pr, intended head
  python3 - "$S" "$1" "$2" "$3" <<'PY'
import json, os, re, sys
from pathlib import Path
state,merged,pr,head=sys.argv[1:];root=Path(state)
if not re.fullmatch(r'[0-9a-f]{40}',merged):raise ValueError('invalid merged SHA')
intent=root/('slot-merge-intent-'+pr+'.json')
if json.loads(intent.read_text())!=dict(pr=int(pr),head=head):raise ValueError('merge intent mismatch')
with (root/'slot-merged-heads').open('a') as f:
    f.write(f'{merged} {pr} {head}\n');f.flush();os.fsync(f.fileno())
# A transient unreadable GitHub response may already have raised detection.
# Remove only this positively reconciled commit, retaining unrelated movement.
alert=root/'enforcement-outside-merges.json'
if alert.exists():
    data=json.loads(alert.read_text());data['commits']=[x for x in data['commits'] if x!=merged]
    if data['commits']:
        tmp=alert.with_suffix('.tmp');tmp.write_text(json.dumps(data)+'\n');os.replace(tmp,alert)
    else:alert.unlink()
intent.unlink()
PY
}
slot_merge_reconcile() { # optional pr; unknown transport is detection only
  local pending n head result merged deadline=$((SECONDS + 20))
  export -f gh  # bounded read child uses the same metered transport
  for pending in "$S"/slot-merge-intent-*.json; do
    [ -f "$pending" ] || continue
    [ "$SECONDS" -lt "$deadline" ] || { log "merge intent reconciliation budget reached; remaining observations deferred"; break; }
    n=$(jq -er '.pr | select(type=="number" and .>0 and floor==.)' "$pending") || { log "invalid merge intent $pending"; continue; }
    [ -z "${1:-}" ] || [ "$n" = "$1" ] || continue
    head=$(jq -er '.head | select(test("^[0-9a-f]{40}$"))' "$pending") || continue
    result=$(timeout -k 1 5 bash -c 'gh api "$1"' _ "repos/$R/pulls/$n" 2>/dev/null) || { log "merge intent #$n: GitHub observation unknown"; continue; }
    merged=$(printf '%s\n' "$result" | jq -er --arg head "$head" --argjson pr "$n" 'select(.number==$pr and .merged==true and .head.sha==$head) | .merge_commit_sha | select(test("^[0-9a-f]{40}$"))') || continue
    slot_merge_record "$merged" "$n" "$head" || log "merge intent #$n: journal reconciliation failed"
  done
  return 0
}
