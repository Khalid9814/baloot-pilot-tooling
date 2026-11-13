# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import time, os
S = '/home/khalid/work/baloot-autopilot3/baloot-state'
open(S + '/guidance-1686.md', 'w').write('''# Supervisor guidance for PR #1686 CI-READY-2 P1 (2026-11-08T14:40Z, after ESCALATE at 14:12Z)
Root cause of the open P1 (status-ledger gate ERR_RUNTIME_CLOSURE_WORKFLOW_TRIGGER_CONTRACT): this PR converts
.github/workflows/runtime-recovery-007g-multi-instance-smoke-ci.yml to `workflow_call`. AGENTS.md (docs/agents/REVIEW_REPAIR_MERGE.md,
Merge Gate step 3) says: "Keep the canonical 007G workflow shape unchanged". scripts/verify-status-ledger.mjs enforces exactly that.
So the fix is NOT to change the verifier (out of scope, and it guards a governance rule). Do this:

1. Restore runtime-recovery-007g-multi-instance-smoke-ci.yml to its origin/main bytes (git checkout origin/main -- <file>).
   Remove its call from ci-ready.yml and from the classifier/plan (scripts/ci-execution-plan.json, ready-classifier) and adjust the
   contract tests that expected it centralised. It keeps its own existing trigger (it already skips drafts on main).
   Record in the PR body: 007G excluded from centralisation because of the AGENTS canonical-shape rule.
2. Fix the reviewer follow-ups, because each one can break the Ready lane:
   a. distinct concurrency groups for the caller (ci-ready.yml) and every called reusable workflow (a shared group cancels Ready CI);
   b. grant the caller the permissions the called workflows need (`actions: read`, `checks: read` where requested); reusable workflows
      cannot elevate permissions;
   c. fail closed: if the classifier fails, mobile_affected must default to TRUE (run the lane), never false.
3. Run and record with exit codes: node scripts/verify-status-ledger.mjs (must be 0), the Ready contract tests you changed,
   node --test scripts/ci/*.test.mjs scripts/ci-execution-plan.test.mjs, and `git diff --check origin/main`.
4. Update the PR body with .autopilot/pr-body-update.md (lesson 34). Every .github change still needs the owner approval of the
   exact final diff before merge (the pilot handles that marker); do not mark anything as approved yourself.
''')
os.rename(S + '/ESCALATE-1686', S + '/ESCALATE-1686.handled-' + time.strftime('%H%M', time.gmtime()))
open(S + '/fixcount-1686', 'w').write('0\n')
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write(
 '37. (2026-11-08, ESCALATE-1686/1659 never woke the supervisor) A background job started from a systemd service dies when the service main process exits. Anything that must outlive the slot (supervisor wake) runs as its own transient unit (systemd-run --user --collect); sknana sends it through khalidWorks.\n'
 '38. (2026-11-08, #1686) Before changing a workflow, check the AGENTS rules about workflow shape (for example "Keep the canonical 007G workflow shape unchanged"). A verifier that enforces such a rule is never edited to make a change pass; the change is narrowed instead.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T14:40Z ROOT FIX lesson 37: prep escalation wake was a bg subshell killed by systemd at slot exit (no esc-* wake ever delivered) -> wake_sup() via systemd-run (sknana via KW_SSH), conflicts escalation wakes too. ESCALATE-1686 handled: root = 007G canonical-shape AGENTS rule vs workflow_call conversion; guidance-1686 (restore 007G, fix concurrency/permissions/fail-closed mobile), fixcount 0, re-armed. Lesson 38.\n')
print('ok')
