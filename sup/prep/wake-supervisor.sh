# Supervisor 2026-11-08 (lesson 37, ESCALATE-1686 and ESCALATE-1659 never woke the supervisor): the wake ran as a background
# subshell followed by `exit 0`, and systemd stops every process of the prep@ unit when its main process exits, so the wake was
# killed before it even stamped. It now runs as its own transient unit (survives the slot), on khalidWorks (sknana goes over KW_SSH).
# The message must not contain single quotes.
wake_sup() { # <dedupe-key> <message>
  local k=$1 m=${2//\'/}
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "systemd-run --user --collect --quiet /usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py sup/wake-supervisor.sh '$k' '$m (from sknana)'" > /dev/null 2>&1 || true
  else
    systemd-run --user --collect --quiet /usr/bin/python3 -B "$D/sup/run-landed.py" sup/wake-supervisor.sh "$k" "$m" > /dev/null 2>&1 || true
  fi
}
