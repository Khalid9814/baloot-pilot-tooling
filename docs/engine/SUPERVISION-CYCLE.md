# Supervision cycle for the tooling pilot (baloot-pilot-tooling)

Adapted from the Aqar supervisor's working method (2026-11-16). The supervisor is
the Suknana supervisor session; merges are delegated to it by the owner under the
gate below.

## Every ~20 minutes (self-rescheduling check-in, hourly safety net)

In this order:

1. Pilot health on Suknana (`UbuntuSSD`): `systemctl --user` state of
   `tooling-pilot.timer`/`.service`, last lines of
   `~/work/tooling-pilot/pilot-log.txt`, free memory, `STOP` present?
2. Logins still valid: `gh auth status`, `codex login status`.
3. Issues: `pilot:failed` (diagnose, fix the issue text or the slot, re-label
   `pilot:ready`), `pilot:working` older than the Codex timeout (stuck run).
4. Pilot draft PRs: review the diff yourself; if sound, mark Ready, wait for the
   automatic Codex review; hosted qualification starts by itself on Ready and on every push.
5. Open PRs with review findings on the current head: fix small ones directly;
   larger ones become a new `pilot:ready` issue or a direction comment.
6. Green PRs: merge (gate below), then check main stayed green.
7. Queue: keep 1-3 `pilot:ready` issues, small and independent, highest value
   first.
8. One line per action in `COORDINATION_LOG.md` when it matters.

## CI budget (owner, 2026-11-16: ration hosted CI like the Aqar pilot)

There are two qualification tiers:
- Hosted `pilot-qualification` starts on opened, reopened, ready_for_review and synchronize of an eligible
  PR into `main` (owner decision 2026-12-02); the label only re-runs it by hand. It runs on `pull_request_target` from `main`, with one hosted
  qualification at a time.
- The local tier is `sup/ci/local_qual.sh <PR>`, run on the supervisor host
  from a clean checkout of current `main`. It accepts a PR only when every path
  in the diff from current `main` to the PR head is under `sup/tests/` (except
  `runtime-entry-inventory.json`) or matches `docs/**/*.md`, and no path is a
  sealed closure member. Classification compares the PR head with current
  `main`.

Both tiers publish the `pilot-gate` commit status on the qualified head through
the dedicated GitHub App. The hosted publisher is a separate `publish-gate` job
using the `pilot-gate` environment, whose deployment-branch policy admits only
`main`. The local tier publishes through `sup/ci/gate_status.py`.
`pilot-gate` is qualification evidence only; it is not merge authority.

Use one qualification per final head. The hosted and local tiers each qualify
the exact head, and a moved head does not count as evidence for the new head.

Before releasing a PR to either tier:
- Local pre-qualification first: size guard, runtime entry fence, and the full
  unit suite on Python 3.12 compared with main's failure set; any new failure
  blocks qualification. Sealed closure members (`sup/prep/closure.json`,
  `sup/baloot/closure.json`) are checked before the run, not discovered by it.
- Never re-run a failed qualification for the same cause; fix and pre-qualify
  again first.
- Hosted qualification runs in parallel across PRs (one concurrency group per PR,
  owner decision 2026-11-20). Do not push or relabel the same PR while its run is queued:
  GitHub keeps one pending job per group, so a third queued run for that PR
  displaces the older pending one, which then publishes `failure` (`sup/ci/README.md`).

## Merge gate (all required, checked immediately before merging)

- Codex and Sonnet are both clean on the exact head.
- `pilot-gate` is `success` on that head. Until the `main` ruleset is active,
  the hosted run or local qualification must have succeeded on that head.
- Review threads are resolved, and the PR is mergeable.
- The PR is not draft, has no conflicts, and its base is current enough to merge
  cleanly; re-check the next PR after main moves.
- Add the PR to the merge queue bound to the expected head
  (`gh pr merge <n> --match-head-commit <sha>`). The queue builds a merge group with
  current `main`, runs the required check `Pilot selftest and E2E` on it
  (`merge_group` trigger), and squash-merges it. Never use `--admin`.

Owner decision 61 (2026-11-28): the repository moved to `KhalidWorks/Autopilot-tooling`
so that `main` can use a merge queue. The `main-up-to-date` ruleset is active. It
blocks deletion and force pushes, requires `Pilot selftest and E2E` with strict
up-to-date off, and enables the merge queue (squash, all-green grouping, up to 3
entries built, 90-minute check timeout). A PR no longer has to be updated by hand
after another PR merges.

Findings (owner order 2026-11-13, confirmed 2026-11-16): P0 and P1 block. A P2
blocks when it is security-related or dangerous (fail-open in a gate, verifier,
monitoring or authority path; hidden information; data loss; stale-action
acceptance) or its impact is uncertain. Any other P2 is recorded as a follow-up
issue linked from its thread, and the PR merges. Never merge with `--admin`. When the same area keeps producing
findings round after round, stop patching: narrow or redesign the change (or drop
the mechanism) rather than merging with a finding open.

## Pilot issues

The pilot's sandbox has no network. Every `pilot:ready` issue is self-contained:
it carries the finding text, the exact reference code when porting, the files to
touch and the tests to add. Never ask the pilot to fetch a branch or a URL.

## Escalation

A run that fails twice for the same reason is classified (protected path, diff
too large, syntax, size guard, tests, Codex timeout) and fixed at the root: the
issue text, the prompt in `sup/engine/tooling-pilot.sh`, or the gate. Changes to
the merge gate or safety checks need an independent review before they land.

## Always the owner's decision

Closing a PR, production deploys, permissions, secrets, product priorities,
anything the owner restricted explicitly, and any disagreement between sessions.

## Lessons carried over

- Read the existing rules and code before proposing a mechanism; it may exist.
- Verify every number against the source before stating it.
- A change to a safety gate is reverted if two independent reviews call it wrong.
