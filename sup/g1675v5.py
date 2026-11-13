# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/baloot-state/guidance-1675.md'
add = '''

## v5 2026-11-08T13:50Z: supervisor ran the command to completion (do not stop it with Ctrl-C again)
Supervisor diagnostic on khalidWorks, exact head 5553decc75535da287321fbc59bd220c9c728361, clean detached worktree,
`npm ci` exit 0, then `npm run test:verifier-targets`: it COMPLETES in about 285 s (it does not hang; on sknana's HDD it
is slower, so let it finish) with exit 1. The only failing test is
`scripts/ci-parity-report-gates.lifecycle.test.mjs` "all runner lanes use a disposable worktree and leave the checkout
byte-identical" (expected lane `rec-01a-real-postgres` in the output). The SAME test fails identically on origin/main
5d8958d89 (node --test of that file: 6 pass, 1 fail, same test), so it is PRE-EXISTING and outside this PR's scope.
The nightly Baloot Governance CI on main (which runs `npm run test:verifier-targets`) is green (run 42438381257 at 77f9c6b3).
Raw logs: baloot-state/diag-1675-vt.log and diag-1675-main.log on khalidWorks.

What to do this round (no code change is needed for this finding):
1. Run the command once to completion yourself (`npm_config_cache=$PWD/.autopilot/npm-cache npm run test:verifier-targets; echo EXIT=$?`)
   with a long enough tool timeout (10 minutes). Do not interrupt it. Note EXIT and that every stab-publication test passed.
2. Write the COMPLETE corrected PR body to .autopilot/pr-body-update.md (lesson 34). In Verification record: your command and
   EXIT, the passing stab-publication test names, the single pre-existing failure with the main-comparison evidence above,
   and that the required GitHub Baloot Governance CI run at Ready judges this command (owner exception #1527 c6699296350;
   the merge gate requires it green). Do not claim EXIT=0 locally.
3. Do not edit the lifecycle test or the verifier. A root fix of the local-only lifecycle failure is a separate follow-up task.
'''
open(p, 'a').write(add)
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T13:50Z #1675 DIAG RESULT: lifecycle test fails identically on origin/main 5d8958d89 (pre-existing, out of scope); main nightly governance CI green; PR head CI all skipped (draft). guidance-1675 v5 written (run to completion, record via pr-body-update.md, GitHub CI at Ready judges). FOLLOW-UP for owner: local-only failure of ci-parity-report-gates.lifecycle.test.mjs on kW+sknana (root-cause task).\n')
print('ok')
