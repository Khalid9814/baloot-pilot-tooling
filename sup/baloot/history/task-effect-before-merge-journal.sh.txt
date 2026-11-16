# Persist the exact authorized head before PUT; reconcile before observing main.
slot_merge_intent() { # pr, exact head
  python3 - "$S" "$1" "$2" <<'PY'
import json, os, re, sys, tempfile
from pathlib import Path
state,pr,head=sys.argv[1:]
if not re.fullmatch(r'[1-9][0-9]*',pr) or not re.fullmatch(r'[0-9a-f]{40}',head):
    raise ValueError('invalid merge intent')
root=Path(state);path=root/('slot-merge-intent-'+pr+'.json')
with tempfile.NamedTemporaryFile(mode='w',dir=root,prefix='.merge-intent-',delete=False) as f:
    json.dump(dict(pr=int(pr),head=head),f);f.flush();os.fsync(f.fileno());tmp=f.name
os.replace(tmp,path)
fd=os.open(root,os.O_DIRECTORY)
try:os.fsync(fd)
finally:os.close(fd)
PY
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
