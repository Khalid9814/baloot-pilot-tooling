#!/usr/bin/env bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor sends exact canonical question bytes; KEY is the durable question id.
set -euo pipefail
if [ "${1:-}" = clarify ]; then
  if [ $# -ne 3 ]; then
    echo "usage: $0 clarify QUESTION_ID 'Arabic follow-up'" >&2
    exit 2
  fi
  D=$(cd "$(dirname "$0")/.." && pwd)
  exec python3 -B "$D/sup/owner_telegram_parts/clarification.py" "$@"
fi
if [ $# -ne 2 ] && { [ $# -ne 4 ] || [ "${3:-}" != "--attempt" ]; }; then
  echo "usage: $0 KEY 'canonical question' [--attempt N]" >&2
  exit 2
fi
D=$(cd "$(dirname "$0")/.." && pwd)
if [ $# -eq 2 ]; then
  exec python3 "$D/sup/owner_telegram.py" ask "$1" "$2"
fi
exec python3 "$D/sup/owner_telegram.py" ask "$1" "$2" --attempt "$4"
