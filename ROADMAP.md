# Development plan and qualification record

The owner approved this 14-PR execution sequence on 2026-11-14. Delivery numbers
below are not a replacement numbering for the original repair12 S stages. Check
the full agreement before assigning an undocumented S-stage scope. Keep each
change reviewable; newly discovered behavioral defects need explicit scope and
separate fixes rather than being hidden in extraction changes.

## Baseline

At `f66a87d84af3647db6af5683e4d9d035f5659d3c`:

- S1: prep extraction, size policy and snapshot retirement merged in #31.
- S8: cloud-review extraction merged in #30.
- F01–F20: covered by merged fixes #32–#45; merge history alone is not runtime
  verification on a later head.
- CI portability/source assembly and G01 hosted qualification are in place
  (#27, #29 and #46).
- Eighteen entries in `sup/checks/size-debt.json` exceeded 600 physical
  lines. These are recorded migration exceptions, not permission to grow them.
- At that baseline, current-head CI and main protection had not been verified.
  The new session can read PRs and Actions through the GitHub connector.

## Current delivery evidence

Deliveries 1–13 are merged as #47–#59. Each final candidate received completed
GitHub Codex review with no open findings and successful exact-head hosted
qualification. The compact [delivery evidence ledger](sup/ci/plan-delivery-evidence.json)
records every head, CI trusted base, run/attempt/job, artifact digest, review
receipt, test counts and merge. Its construction independently rechecked the
retained ZIP identities and all 81 E2E handoff hashes for each delivery.

The ledger also records integration trees. Where an unchanged candidate was
qualified against a stacked parent, that parent's tree matched current main and
a clean merge produced the qualified candidate tree. Actual merge parents and
trees were checked afterward. This does not label the new merge SHA as reviewed
or claim that a separate postmerge run passed.

All 18 original Python/shell size exceptions are retired. S12 retains 10 exact
byte-bound evidence/archive/certificate exceptions plus separately verified
sealed-vendor and generated-worker exemptions; see [STRUCTURE.md](STRUCTURE.md)
and [S12 policy](sup/checks/S12.md). The 256-KiB ceiling is a new explicit
implementation policy, not an inferred term of the unavailable repair12 text.
The inventory at `8bb7380` reflects the retirement in #87.
[Exception inventory](sup/checks/other-text-debt.json).

On 2026-11-14 the latest connector read still reported main `protected: false`,
required checks disabled/empty, and no repository rulesets. The detailed
protection endpoint is unavailable to the integration. The owner authorized
completion with the supervisor manually enforcing same-head GitHub Codex review
and hosted qualification before every merge. This is not GitHub enforcement;
the administration gap remains explicit. No deployment or live operation follows
from source-plan completion.

#523 added merge-group qualification. The 2026-11-28 operating record in #524
describes the `main-up-to-date` ruleset, merge queue and required
`Pilot selftest and E2E` aggregator. Current live settings are UNVERIFIED
in this offline audit. See the [recorded ruleset](sup/ci/README.md#merge-queue-owner-decision-61-2026-11-28).

See the [roadmap changes](docs/engine/ROADMAP-CHANGES.md) for per-delivery
source and test anchors and the shared-plan audit at `8bb7380`.

## Delivery sequence

| PR | Scope | Completion evidence | Status |
| --- | --- | --- | --- |
| 1 | Roadmap, current status, exact candidate checkout and retained CI identity | Static validation, hosted qualification and Codex review of the final head | DONE. Merged [#47](https://github.com/KhalidWorks/Autopilot-tooling/pull/47), qualified/reviewed `8415781` |
| 2 | Split `baloot.sh`; consolidate legacy snapshot cleanup (S2 follow-up) | Snapshot lifecycle tests retain in-use and undecidable files | DONE. Merged [#48](https://github.com/KhalidWorks/Autopilot-tooling/pull/48), qualified/reviewed `d2c6ebc` |
| 3 | Split `sup/owner_telegram.py` and its large tests | Authority, decision application and recovery contracts preserved | DONE. Merged [#49](https://github.com/KhalidWorks/Autopilot-tooling/pull/49), qualified/reviewed `9a802e7` |
| 4 | Split `sup/landing.py` and tests; audit trusted-base/source-root propagation | Isolated assembly and refusal/recovery tests; no candidate-selected anchor | DONE. Merged [#50](https://github.com/KhalidWorks/Autopilot-tooling/pull/50), qualified/reviewed `4d74985` |
| 5 | Split `sup/plan-next.py` | Selection, eligibility and priority behavior preserved | DONE. Merged [#51](https://github.com/KhalidWorks/Autopilot-tooling/pull/51), qualified/reviewed `d6d978e` |
| 6 | Split `sup/plan_evidence.py` | Evidence identity, transient retry and cache behavior preserved | DONE. Merged [#52](https://github.com/KhalidWorks/Autopilot-tooling/pull/52), qualified/reviewed `1fede0a` |
| 7 | Split `sup/agreement_producer.py` and tests | Agreement identity and incomplete/conflicting input refusals preserved | DONE. Merged [#53](https://github.com/KhalidWorks/Autopilot-tooling/pull/53), qualified/reviewed `172fb14` |
| 8 | Split `sup/isolate.py` and isolation tests | Full hosted isolation regressions; no boundary relaxation | DONE. Merged [#54](https://github.com/KhalidWorks/Autopilot-tooling/pull/54), qualified/reviewed `ae1955a` |
| 9 | Split `watchdog.py` and `sup/health_invariants.py` | Critical health signals and incident identity preserved | DONE. Merged [#55](https://github.com/KhalidWorks/Autopilot-tooling/pull/55), qualified/reviewed `e2231c3` |
| 10 | Split `sup/cmdlink-worker.sh` | Worker execution and generation-identity contracts preserved | DONE. Merged [#56](https://github.com/KhalidWorks/Autopilot-tooling/pull/56), qualified/reviewed `205afa8` |
| 11 | Split remaining large sync, plan-enforcement and remedy test files | Complete discovery, original assertions and coverage retained | DONE. Merged [#57](https://github.com/KhalidWorks/Autopilot-tooling/pull/57), qualified/reviewed `ca8c837` |
| 12 | Split internals of `sup/tests/e2e/run.py` | One connected scenario and entrypoint; complete current-candidate report | DONE. Merged [#58](https://github.com/KhalidWorks/Autopilot-tooling/pull/58), qualified/reviewed `be9b43f` |
| 13 | Complete S12 size coverage and remaining text debt | New explicit byte policy, other suffixes/extensionless files, physical shipped inventory and exact exceptions | DONE. Merged [#59](https://github.com/KhalidWorks/Autopilot-tooling/pull/59), qualified/reviewed `d85e059` |
| 14 | Reconcile debt, update operating documentation and close roadmap | Final-head qualification and review; every remaining exception explicit | PARTIAL. Merged [#60](https://github.com/KhalidWorks/Autopilot-tooling/pull/60) as `e18da80`. Candidate tree matches `10235cc`. Final conversation receipt UNVERIFIED offline. |

PR 1 establishes the baseline. PRs 2–4 handle control paths; PRs 5–10 handle the
remaining modules. PRs 11–13 follow the relevant module splits. PR 14 closes
the plan only after the required evidence exists. Changed candidate heads require new exact-head qualification and GitHub Codex
review. An unchanged qualified candidate may retain its evidence when the
CI-recorded trusted base is its ancestor, that base and current main have
identical trees, and a clean merge produces exactly the qualified candidate
tree. Record that integration proof and verify the actual merged tree; otherwise
integrate current main normally and renew evidence. Repository ancestry and
merge-queue requirements still apply if enabled. File movement or passing syntax
checks never establish completion.

## Required gates for every PR

1. Preserve entry paths and behavior unless a behavioral change is explicitly
   scoped. Retain extraction/contract evidence and all existing assertions.
2. Keep cloud work to development, review and static checks. Runtime execution
   belongs to the existing GitHub-hosted qualification workflow. Do not weaken
   isolation or run application/tests outside the required boundary.
3. Require completed provisioning, selftest and E2E for the exact final candidate
   SHA, with retained identity and logs. Historical successes do not transfer.
4. Obtain GitHub Codex review of the same final head with no unresolved error findings.
   Fix findings, rerun required checks and renew review after changes. Never
   merge merely because implementation is finished or an older review passed.
5. Do not grow the frozen size exceptions, reduce assertions or turn failures
   into skips. Preserve the sealed `companion/` vendor sources; any provenance
   migration requires its own owner-approved scope.
6. Do not start the live pilot, import production state/secrets, call paid models,
   deploy or change security settings during this work.

Repository administration must separately verify that main requires
`Pilot selftest and E2E`, reviewed changes and protection against unreviewed
updates. A workflow change cannot establish those settings. Record missing
enforcement or access blockers explicitly; never claim they were enabled.
Per the subsequent owner mandate, the supervisor manually verifies GitHub
Codex review and exact-head qualification before each authorized merge.

## Final closure receipt

Delivery 14 carries the verified delivery-1–13 ledger and reconciles operating
and qualification documentation. It completes only when its own final head has
completed GitHub Codex review without open findings, successful hosted
provisioning/selftest/E2E with matching retained identity, and an authorized
merge whose actual tree matches the qualified candidate.

The final closure PR records its head, review receipt, CI run/attempt/job,
artifact digest, test counts, integration proof and merge SHA in its final
conversation receipt. Those future values cannot be embedded into their own
premerge commit. Read that receipt alongside the committed ledger; no extra
unreviewed commit is needed to announce completion. The GitHub artifact retention
is 14 days, so the ledger and final receipt preserve verified identities and
results separately from the expiring log downloads.
