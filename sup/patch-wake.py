# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()

# helper, defined right before claim_pr()
anchor = 'claim_pr() { if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]'
assert s.count(anchor) == 1
helper = '''# Supervisor 2026-11-08 (lesson 37, ESCALATE-1686 and ESCALATE-1659 never woke the supervisor): the wake ran as a background
# subshell followed by `exit 0`, and systemd stops every process of the prep@ unit when its main process exits, so the wake was
# killed before it even stamped. It now runs as its own transient unit (survives the slot), on khalidWorks (sknana goes over KW_SSH).
# The message must not contain single quotes.
wake_sup() { # <dedupe-key> <message>
  local k=$1 m=${2//\\'/}
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    $KW_SSH "systemd-run --user --collect --quiet bash /home/khalid/work/baloot-autopilot3/sup/wake-supervisor.sh '$k' '$m (from sknana)'" > /dev/null 2>&1 || true
  else
    systemd-run --user --collect --quiet bash "$D/sup/wake-supervisor.sh" "$k" "$m" > /dev/null 2>&1 || true
  fi
}
'''
s = s.replace(anchor, helper + anchor)

old = '''    ( bash "$D/sup/wake-supervisor.sh" "esc-$fixpr" "PR #$fixpr ESCALATED after $cnt fix rounds on ${BALOOT_HOST:-khalidWorks}. Evidence: baloot-state/evidence-$fixpr.md; handle ESCALATE-$fixpr." > /dev/null 2>&1 & )'''
assert s.count(old) == 1, 'esc wake'
s = s.replace(old, '''    wake_sup "esc-$fixpr" "PR #$fixpr ESCALATED after $cnt fix rounds on ${BALOOT_HOST:-khalidWorks}. Evidence: baloot-state/evidence-$fixpr.md; handle ESCALATE-$fixpr."''')

# conflicts escalation also wakes
old2 = '''      echo "$fixpr conflicts $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"'''
assert s.count(old2) == 1, 'conflicts'
s = s.replace(old2, old2 + '''
      wake_sup "esc-$fixpr" "PR #$fixpr ESCALATED (conflicts) on ${BALOOT_HOST:-khalidWorks}. Evidence: baloot-state/evidence-$fixpr.md; handle ESCALATE-$fixpr."''')
open(p, 'w').write(s)

# KW_SSH must be defined before wake_sup is used: check
i_def = s.find('KW_SSH=')
print('KW_SSH defined at', i_def, 'helper at', s.find('wake_sup() {'))
print('ok')
