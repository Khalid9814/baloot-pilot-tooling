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
   automatic Codex review, then add `pilot-qualification` once.
5. Open PRs with review findings on the current head: fix small ones directly;
   larger ones become a new `pilot:ready` issue or a direction comment.
6. Green PRs: merge (gate below), then check main stayed green.
7. Queue: keep 1-3 `pilot:ready` issues, small and independent, highest value
   first.
8. One line per action in `COORDINATION_LOG.md` when it matters.

## CI budget (owner, 2026-11-16: ration hosted CI like the Aqar pilot)

Hosted `pilot-qualification` costs about 45 runner-minutes per run. Before adding
the label:
- Local pre-qualification first: size guard, runtime entry fence, and the full
  unit suite on Python 3.12 compared with main's failure set; any new failure
  blocks the label. Sealed closure members (`sup/prep/closure.json`,
  `sup/baloot/closure.json`) are checked before the run, not discovered by it.
- One qualification per final head, after a clean Codex review. Never re-run a
  failed run for the same cause; fix and pre-qualify again first.
- Prefer one run at a time; label the next PR when the previous run finishes.

## Merge gate (all required, checked immediately before merging)

- Two independent reviews on the exact head (owner, 2026-11-16): Codex and an
  independent Claude reviewer, with no blocking finding open.
- `pilot-qualification` succeeded on that same head.
- PR is not draft, has no conflicts, base is current enough to merge cleanly.
- Merge with the expected head SHA. One PR at a time; re-check the next PR after
  main moves.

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
