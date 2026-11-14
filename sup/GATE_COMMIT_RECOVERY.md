# Gate commit failure recovery (F03 / A2-09)

Both `gate_and_fix` definitions use the shared save helpers in
`gate-summary.sh`. A failed stage, index read, commit, or clean-tree check
terminates the current invocation with exit code **70**. It does not return to
a caller that might squash, run the destructive gate cleanup, or publish before
checking the result. An unfinished writer merge is retained, never aborted.

Each attempt retains its command output in `$W/gate-save-*.log`. On failure,
the helper tries to create a unique `$S/gate-save-failure.*` directory containing:

- `incident`: phase, command exit status, HEAD, original checkout/run paths,
  and capture status.
- `index.patch`: staged changes relative to the recorded HEAD.
- `worktree.patch`: unstaged changes relative to the index.
- `untracked.list` and `untracked.tar`: untracked, non-ignored files.
- `command.log`, `status.z`, and `tar.log`: diagnostic evidence.
- `complete`: written only if all capture commands and the incident write succeed.

An `ESCALATE-task-*` marker points to the retained directory. Incomplete captures
remain available but do not claim completeness. If the state directory cannot
be written, the invocation still stops and logs the original checkout and
command-log paths. The checkout and its Git metadata are never deleted by this
failure path; existing prep EXIT traps may additionally capture task custody.

For a normal non-conflicted index, recovery can be checked in a disposable
checkout at the recorded HEAD: apply `index.patch` using `git apply --index`,
then apply `worktree.patch`, then extract `untracked.tar`. Skip empty patches.
Do not automatically apply recovery artifacts to another head. The original
checkout remains authoritative for unfinished merges, ignored files, Git
metadata, and unpublished commits; the patch archive is not a full repository
backup. Resume only after diagnosing the save failure and revalidating the
ordinary publication and authority gates.

Focused regression command:

```sh
python3 -B -m unittest -v sup.tests.test_gate_commit_retention
```

Tests use real temporary Git repositories and hooks, with local gate/model
fixtures. They check failure retention, archive restoration, stopping before
cleanup/publication, capture failure, and successful commit paths. They do not
replace full selftest, E2E, independent review, or verified landing.
