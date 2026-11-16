#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Pin and syntax-check the complete explicit closure before loading any helper.
_baloot_entry=$(readlink -f "${BASH_SOURCE[0]}") || exit 1
# Hold the source directory before bootstrap reads; children inherit the lease.
exec {BALOOT_SNAPSHOT_FD}< "$(dirname "$_baloot_entry")" || exit 1
flock -s "$BALOOT_SNAPSHOT_FD" || exit 1
_baloot_code_origin=/home/khalid/work/baloot-autopilot3
_baloot_root=$(python3 -B - "$_baloot_entry" "$_baloot_code_origin" <<'BALOOT_SNAPSHOT'
import hashlib, json, sys
from pathlib import Path
try:
    entry = Path(sys.argv[1])
    manifest_raw = (entry.parent / 'sup/baloot/closure.json').read_bytes()
    if hashlib.sha256(manifest_raw).hexdigest() != 'e49ff3acb4da7c1c277d853bc73d6e0be45bb7ead0eb625596e89e03aedd3a1c':
        raise ValueError('closure manifest digest mismatch')
    name = 'sup/prep/snapshot.py'
    path = entry.parent / name
    if not path.stat().st_mode & 0o444:
        raise ValueError('unreadable snapshot bootstrap')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != json.loads(manifest_raw)['files'][name]:
        raise ValueError('snapshot bootstrap digest mismatch')
    exec(compile(raw, str(path), 'exec'))
except Exception as error:
    print('baloot snapshot refused: ' + str(error), file=sys.stderr)
    sys.exit(1)
BALOOT_SNAPSHOT
) || exit 1
if [ "$_baloot_entry" != "$_baloot_root/baloot.sh" ]; then
  # Preserve the independently pinned ORIGINAL directory, not the partial
  # private shell snapshot opened after reexec. The observer treats this
  # descriptor number only as a locator and rechecks kernel/source identity.
  TASK_PRODUCER_SOURCE_FD=$BALOOT_SNAPSHOT_FD
  export TASK_PRODUCER_SOURCE_FD
  BALOOT_SNAPSHOT="$_baloot_root/baloot.sh" exec bash "$_baloot_root/baloot.sh" "$@"
  echo 'snapshot exec failed; refusing live execution' >&2; exit 1
fi
. "$_baloot_root/sup/baloot/snapshot.sh"
source "$BALOOT_SOURCE_ROOT/sup/patch-id.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/runtime.sh"
tg() { # optional Telegram; the owner fills ~/.config/baloot-autopilot/telegram.env himself
  local f=/home/khalid/.config/baloot-autopilot/telegram.env
  [ "${BALOOT_NOTIFY:-0}" = 1 ] && [ -r "$f" ] || return 0
  ( local response; . "$f"; [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ] && \
    response=$(curl --fail-with-body -sS --write-out '\n%{http_code}' "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      --data-urlencode "chat_id=${TELEGRAM_CHAT_ID}" --data-urlencode "text=Baloot: $1") && printf '%s' "$response" | jq -es 'length==2 and (.[0]|type=="object" and .ok==true) and (.[1]|type=="number" and .>=200 and .<300)' >/dev/null )
}
. "$BALOOT_SOURCE_ROOT/sup/baloot/repair.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/publication.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/disposition.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/evidence.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/merge-journal.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/review-runtime.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/startup.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/active-slot.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/idle-maintenance.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/admission.sh"
. "$BALOOT_SOURCE_ROOT/sup/baloot/checkout.sh"
