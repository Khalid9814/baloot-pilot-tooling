#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 160 (owner 2026-11-10 «ابدا فيها كلها»: #1696 left with no state label, B3a gate lines ignored, a hold wiping "prepared"):
# one invariant pass per merge-slot tick. Repairs what is mechanically safe, alerts (ESCALATE-state-*) on the rest.
#  I1 every open PR labelled autopilot has exactly one state label (needs-fix|prepared|preparing|hold|escalated); none -> needs-fix (safe: a prep
#     slot re-evaluates it); prepared+needs-fix together -> drop prepared.
#  I2 every queued packet has TASK_CODE and parseable gate lines (GATE-MERGED: numbers; GATE-TASK-MERGED: codes).
set -uo pipefail
D=${BALOOT_STATE_CHECK_ROOT:-/home/khalid/work/baloot-autopilot3}
S=$D/baloot-state
R=Khalid9814/baloot-platform
outcomes="$D/sup/claim_outcomes/__init__.py"
log() { echo "$(date -u +%FT%TZ) [state-check] $*" >> "$D/baloot-log.txt"; }
if ! python3 -B "$outcomes" "$S" 0 check - reconcile \
  >> "$D/baloot-log.txt" 2>&1; then
  log "pending outcome reconciliation failed"
fi
gh pr list -R "$R" --state open --limit 200 --label autopilot --json number,labels --jq '.[] | "\(.number) \([.labels[].name] | join(","))"' 2>/dev/null |
while read -r n labs; do
  # the PR in the merge slot (baloot-state/current) legitimately carries no state label while it merges
  [ "$n" = "$(cut -d" " -f1 "$S/current" 2>/dev/null)" ] && continue
  # A partial/uncertain owner label edit can temporarily leave no state label.
  # I1 must not turn that ambiguity into an unbound needs-fix release either.
  if [ -e "$S/.owner-release-$n.json" ] || [ -L "$S/.owner-release-$n.json" ]; then
    phase=$(python3 - "$S/.owner-release-$n.json" <<'OWNER_PHASE' 2>/dev/null
import json,sys
from pathlib import Path
path=Path(sys.argv[1])
if path.is_symlink():sys.exit(1)
print(json.loads(path.read_bytes()).get('phase',''))
OWNER_PHASE
    )
    case "$phase" in
      prepared|mutating|verified) continue ;;  # only in-flight operations own release custody
      completed|unrelated) ;;  # terminal records do not own a later incident
      *) continue ;;  # malformed/symlinked records still require operator inspection
    esac
  fi
  st=$(echo ",$labs," | grep -oE ',autopilot:(needs-fix|prepared|preparing|hold|escalated),' | wc -l)
  if [ "$st" = 0 ]; then
    if [ ! -e "$S/.owner-release-$n.json" ] && ls "$S"/ESCALATE-"$n".handled-telegram-* > /dev/null 2>&1; then
      continue  # legacy ambiguity applies only to the I1 label gap
    fi
    gh pr edit "$n" -R "$R" --add-label autopilot:needs-fix > /dev/null 2>&1 && log "PR #$n had no state label -> autopilot:needs-fix (I1)"
  elif echo ",$labs," | grep -q ',autopilot:prepared,' && echo ",$labs," | grep -q ',autopilot:needs-fix,'; then
    gh pr edit "$n" -R "$R" --remove-label autopilot:prepared > /dev/null 2>&1 && log "PR #$n had prepared+needs-fix -> dropped prepared (I1)"
  fi
  if echo ",$labs," | grep -q ',autopilot:escalated,' && ! ls "$S"/ESCALATE-"$n" "$S"/ESCALATE-"$n"-* 2>/dev/null | grep -v handled >/dev/null \
     && ls "$S"/ESCALATE-"$n".handled* > /dev/null 2>&1 && ! ls "$S"/ESCALATE-"$n".handled* 2>/dev/null | grep -E "split|close|supersed|stop" >/dev/null; then
    disposition=$(PYTHONPATH="$D/sup${PYTHONPATH:+:$PYTHONPATH}" python3 -B -m disposition.store "$S" "$n" 2>/dev/null)
    if [ "$disposition" = valid ]; then
      incident=$(sha256sum "$S/.owner-release-$n.json" | cut -d' ' -f1)
      error=$(mktemp "$S/.unhold-$n.XXXXXX")
      if bash "$D/sup/unhold.sh" "$n" needs-fix > /dev/null 2>"$error"; then
        python3 -B "$outcomes" "$S" "$n" unhold "$incident" record - delivered "" >/dev/null
        log "PR #$n completed disposition -> released to needs-fix (I3)"
      else
        diagnostic=$(tail -c 2048 "$error")
        python3 -B "$outcomes" "$S" "$n" unhold "$incident" record observation-failure pending "$diagnostic" >/dev/null
        log "PR #$n unhold failed; retry pending: $diagnostic"
      fi
      rm -f "$error"
    elif [ "$disposition" = legacy ] && [ ! -e "$S/.legacy-disposition-rescue-$n" ]; then
      handled=$(find "$S" -maxdepth 1 -name "ESCALATE-$n.handled*" -type f | sort | tail -n 1)
      incident=$(sha256sum "$handled" | cut -d' ' -f1)
      error=$(mktemp "$S/.unhold-$n.XXXXXX")
      if bash "$D/sup/unhold.sh" "$n" needs-fix > /dev/null 2>"$error"; then
        : > "$S/.legacy-disposition-rescue-$n"
        python3 -B "$outcomes" "$S" "$n" unhold "$incident" record - delivered "" >/dev/null
        log "PR #$n legacy-handled-without-record"
      else
        diagnostic=$(tail -c 2048 "$error")
        python3 -B "$outcomes" "$S" "$n" unhold "$incident" record observation-failure pending "$diagnostic" >/dev/null
        log "PR #$n legacy unhold failed; retry pending: $diagnostic"
      fi
      rm -f "$error"
    fi
  fi
done
for pk in "$S"/priority-queue/*.md "$S"/dedicated-queue/*.md; do
  [ -e "$pk" ] || continue
  bad=""
  grep -q '^TASK_CODE:[[:space:]]*[A-Za-z0-9]' "$pk" || bad="$bad no-TASK_CODE"
  g=$(grep -m1 '^GATE-MERGED:' "$pk" | sed 's/^GATE-MERGED://'); [ -z "$g" ] || echo "$g" | grep -qE '^[[:space:]0-9]+$' || bad="$bad bad-GATE-MERGED"
  t=$(grep -m1 '^GATE-TASK-MERGED:' "$pk" | sed 's/^GATE-TASK-MERGED://'); [ -z "$t" ] || echo "$t" | grep -qE '^[[:space:]A-Za-z0-9._-]+$' || bad="$bad bad-GATE-TASK-MERGED"
  [ "$(grep -c '^GATE-MERGED:' "$pk")" -le 1 ] || bad="$bad duplicate-GATE-MERGED"
  if [ -n "$bad" ]; then
    k=$(basename "$pk" .md); [ -e "$S/ESCALATE-state-$k" ] || { echo "queued packet $(basename "$pk"):$bad (lesson 160)" > "$S/ESCALATE-state-$k"; log "packet $(basename "$pk"):$bad -> escalated (I2)"; }
  fi
done
exit 0
