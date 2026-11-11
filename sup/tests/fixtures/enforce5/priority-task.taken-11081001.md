# PRIORITY TASK — HIGH (owner 2026-11-08 «نعم واولية عالية»): root-cause the local ci-parity lane failure on khalidWorks
ISSUE_NUMBER: 1527
TASK_CODE: INV-LOCAL-PARITY-BASHRC
TASK_TITLE: Find why local ci-parity lanes source /etc/bash.bashrc and exit 86/88 on khalidWorks while GitHub passes
KIND: investigation (read-only on the repository). DELIVERABLE: findings in .autopilot/NO_TASK.md, then finish with STATE: NO_TASK
(the pilot logs it; the supervisor reads it). No commit, no PR, no repository edit, no system file edit, no sudo.
BASE_BRANCH: main (fresh). WORK_BRANCH: this pilot checkout's branch (unused; nothing is committed).
EXPECTED_FILES: none (investigation). SAFETY_CHECK: git status clean at the end; nothing outside the checkout and /tmp written.
README_IMPACT: NONE. README_IMPACT_REASON: investigation only.

## Symptoms (supervisor, reproduced 2026-11-08)
- `node --test scripts/ci-parity-report-gates.lifecycle.test.mjs` on khalidWorks: test "all runner lanes use a disposable worktree and
  leave the checkout byte-identical" is INTERMITTENT locally (1 pass, 2 fails out of 3 identical runs, with and without core.hooksPath).
  Failing runs: lanes "finished in 2-3s (exit 88)" (88 = the test's stub saw no 'caller edit' in the lane workspace) and
  29x `/etc/bash.bashrc: line 7: PS1: unbound variable`, starting around "rec-01a-real-postgres ... Using the run-owned disposable
  PostgreSQL cluster". The passing run has 0 PS1 errors. GitHub runs of the same test pass. Same failure blocked #1682 and #1687 locally.
- /etc/bash.bashrc line 7 is the stock `[ -z "$PS1" ] && return` (fails under set -u). The tests already pass BASH_ENV: '' to bash.

## Required answers (with evidence: commands, exit codes, exact file:line)
1. Which process sources /etc/bash.bashrc during the lanes (interactive/login bash? `bash -i`/`-l`? BASH_ENV/ENV inherited? a stub,
   PostgreSQL helper, npm/npx shell, or a Desktop-Commander/systemd environment variable such as PS1/BASH_ENV/SHELLOPTS)? Use strace
   (strace -f -e trace=execve,openat) or `BASH_XTRACEFD`/`PS4` tracing on a single failing run; record the exec chain.
2. Why it is intermittent (which condition differs between passing and failing runs: load/timing, env, cwd, a leftover temp dir...).
3. Is the PS1 error the cause of exit 88, or a side symptom of the same condition?
4. Root fix: where it belongs. (a) repository code (name exact files + a minimal diff proposal; the supervisor opens a task with that
   scope), or (b) host setting (give the exact one-line command; the owner runs any sudo command himself). Never patch the symptom
   (no retry loops, no widened timeouts, no test edits).
Use Context7 / official docs for any bash/strace/git behaviour you rely on, and record the source.
