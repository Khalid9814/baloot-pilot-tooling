#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Supervisor 2026-10-25: re-queue deferred P0 priority tasks once every PR they wait on is merged (or closed).
S=/home/khalid/work/baloot-autopilot3/baloot-state; R=Khalid9814/baloot-platform
for f in "$S"/priority-deferred/*.md; do
  [ -e "$f" ] || continue
  prs=$(head -1 "$f" | sed -n 's/^RETRY-AFTER-MERGE: //p' | tr ',' ' ')
  [ -n "$prs" ] || { echo "malformed $(basename "$f") (no RETRY-AFTER-MERGE header); kept"; continue; }  # deep review 2026-11-08
  ok=1
  for p in $prs; do
    st=$(gh pr view "$p" -R "$R" --json state --jq .state 2>/dev/null)
    [ "$st" = MERGED ] || [ "$st" = CLOSED ] || { ok=0; break; }
  done
  if [ "$ok" = 1 ]; then
    tail -n +2 "$f" > "$S/priority-queue/$(basename "$f")" && rm -f "$f" && echo "released $(basename "$f") (waited on: $prs)"
  else
    echo "still waiting: $(basename "$f") on $prs"
  fi
done
