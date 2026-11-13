# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()
old = '''    echo "$fixpr fix $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"
    log "PR #$fixpr escalated to supervisor after $cnt fix rounds"'''
assert s.count(old) == 1
new = '''    echo "$fixpr fix $S/evidence-$fixpr.md" > "$S/ESCALATE-$fixpr"
    # Lesson 58 (#1685 escalated on sknana at 19:37Z; khalidWorks never saw ESCALATE-1685): the supervisor and the watchdog read
    # khalidWorks' state only, so a sknana escalation is mirrored there (marker + evidence).
    if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
      { $KW_SSH "cat > /home/khalid/work/baloot-autopilot3/baloot-state/evidence-$fixpr.md" < "$S/evidence-$fixpr.md" \\
        && $KW_SSH "echo '$fixpr fix (sknana) /home/khalid/work/baloot-autopilot3/baloot-state/evidence-$fixpr.md' > /home/khalid/work/baloot-autopilot3/baloot-state/ESCALATE-$fixpr"; } > /dev/null 2>&1 \\
        || log "PR #$fixpr: could not mirror the escalation to khalidWorks"
    fi
    log "PR #$fixpr escalated to supervisor after $cnt fix rounds"'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('58. (2026-11-08, #1685) Every escalation must land where the supervisor and the watchdog look (khalidWorks baloot-state): a sknana escalation is mirrored there with its evidence, not only woken.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T19:50Z #1685 escalated on sknana 19:37 (old code, no wake, no kW marker). ROOT FIX lesson 58: sknana escalation mirrored to kW (ESCALATE + evidence). #1685 = Dependabot github-actions bump: local gate cannot pass (commit-trailers expects Codex trailers on Dependabot commit; composite resolver unavailable; verifier-targets pre-existing; typecheck:specs?). Asking owner: Dependabot PRs github-ci-only.\n')
print('ok')
