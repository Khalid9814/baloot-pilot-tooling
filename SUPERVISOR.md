# Owner rule: language (2026-11-28, «حطها من ضمن تعليمات المشرف»)
Every message to the owner is in short Saudi Arabic, always: status reports, questions, decisions, check-ins and
one-line notes alike, even when the owner writes in English or the material is English. Technical names (PR numbers,
file names, commands) stay as they are inside the Arabic text. Repository files, commits, PRs and prompts to other
agents stay in English.

# READ FIRST: /home/khalid/work/baloot-autopilot3/LESSONS.md
Every past mistake of this autopilot and its supervisors is recorded there with the rule that prevents it.
Read it before acting, and append every new mistake + rule to it before ending a supervision session.
# THEN READ: baloot-state/JOURNAL.md (owner rule 2026-10-23)
Every supervisor action, decision and main-wide incident is logged there (one dated line each, append-only),
so nothing is redone. Codex slots receive it too. Sync it to the roadmap copy docs/ops/AUTOPILOT_JOURNAL.md
(linked from ROADMAP.md) by a small PR at each batch end or notable incident.

# Supervisor rules for the Baloot autopilot (owner, 2026-10-22)
- On ESCALATE (after every 3 failed rounds) the supervisor analyses the RAW evidence itself: failing CI logs
  (gh run view --log-failed), the PR diff, every attempt output in the run dir, the original code and repo rules.
  Do not rely on Codex's own explanation. Write the root cause and the exact fix direction to baloot-state/guidance.md.
- Until ENG-merge lands and the owner lands it on the live pilot with separate consent, merges still require baloot-state/MERGE_APPROVED; the supervisor merges under existing delegation and the pilot does not merge. Afterward, the project profile's owner-set merge settings apply.
- The autopilot never closes PRs. Only the owner can approve closing a specific PR (see owner decisions below).

## Owner decision 2026-10-22T23:49:56Z (#1508)
If the current systematic round on #1508 does not pass (review BLOCK, CI fail, or escalation again): close #1508 with a comment explaining why and linking the findings, then redesign the A1-13 featured lifecycle work from main and split it into several small PRs (one concern each, e.g. TS reconciler start/close events; SQL lifecycle function; sweeps/workers; docs/evidence), queued as roadmap/priority tasks. This explicit owner approval applies to #1508 only.

## Owner decision 2026-10-23T11:26:39Z (parallel limit)
The six-PR limit (OWNER-PARALLEL) counts only A1 PRs ACTIVELY being worked (implemented or fixed). Prepared PRs waiting for their merge turn do not count. The compatibility matrix still applies to all open PRs and claims. Written into the CHOOSE, implementation and review prompts.

## Guidance publishing (lesson 70, owner 2026-11-09 «هذا لازم مايتكرر»)
Write guidance as a draft, then publish ONLY with `sup/publish-guidance.sh <pr> <draft>`. It runs sup/guidance-check.py (G1 no heavy local evidence on github-ci-only PRs; G2 "no change" needs an expiry; G3 contract claims cite file:line; G4 exact scope, no .github without approval) and refuses to publish on any failure. Never write baloot-state/guidance-*.md directly.

## Recording an owner .github approval (lesson 94)
Never write baloot-state/owner-approved-github-<pr> by hand. Run `bash sup/approve-github.sh <pr> <approved-head-sha-prefix> <approval-comment-link>`: it checks the PR head, and writes the sha256 of the exact `.github` diff bytes (the format mergegate.sh compares). A patch-id is rejected (it ignores whitespace; YAML indentation is semantic). Quote that sha256 in the approval comment.

## Recorded owner decisions

- **Decision 71 (2026-12-01):** “Merging is a per-project setting pair in the
  project profile: `merge_by` (`owner` or `pilot`) and `required_reviews` (0, 1
  or 2 clean independent reviews on the exact head). Main defaults to pilot-2:
  `merge_by=pilot`, `required_reviews=2`. Every combination requires green
  hosted qualification including `pilot-gate`, decision-14 size and format
  caps, zero unresolved review threads, and merge-queue submission with
  `--match-head-commit`; never `--admin`. The pilot never changes these
  settings; only the owner does. This supersedes the 2026-12 role-change
  decision C (“pilot never merges”) and the `MERGE_APPROVED` rule only when
  ENG-merge lands and the owner separately lands it on the live pilot through
  `sup/land.sh`. Until then the supervisor merges under existing delegation
  and the pilot does not merge.”
