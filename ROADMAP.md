# Remaining development plan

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

- PR [#47](https://github.com/Khalid9814/baloot-pilot-tooling/pull/47), delivery 1,
  merged as `c58b7d293fce28d7163c4c2f362e7e7e931d7a00`, after qualifying
  `8415781332f7d1468cf2b6b39e265b2e66b9654d`. Hosted run
  [43636366688](https://github.com/Khalid9814/baloot-pilot-tooling/actions/runs/43636366688)
  passed retained identity, provisioning, 2,654 enforcement tests, 20 selftest
  checks and 26 E2E seams. GitHub Codex review completed on that same SHA with
  `has_any_findings=false` and `has_unresolved_findings=false` (receipt
  [6883749377](https://github.com/Khalid9814/baloot-pilot-tooling/pull/47#issuecomment-6883749377)).
- On 2026-11-14 the connector's branch read returned `protected: false`, required
  checks empty, and the repository ruleset collection was empty. The detailed
  protection endpoint returned `403 Resource not accessible by integration`.
  Main protection is not established. Under the owner's subsequent supervisor
  mandate to complete the plan, GitHub Codex review and successful exact-head
  qualification are checked manually before each merge. Missing repository
  enforcement remains an explicit administration gap.
- Delivery 2 merged as #48 after exact-head qualification of
  `d2c6ebc2e5eabe471431bd89bbc0983c7e9d660c` and GitHub Codex review without
  findings. Run [43639834668](https://github.com/Khalid9814/baloot-pilot-tooling/actions/runs/43639834668)
  passed 2,667 tests, 20 selftest checks and 26 E2E seams; merge
  `a894fe0a1f94e0b6f7e110fabf1aefa4bf44f5de`.
- Delivery 3 merged as #49 after exact-head qualification of
  `9a802e792dbb1d2dd49c9978b22425dd575791bb` and GitHub Codex review without
  findings. Run [43641297760](https://github.com/Khalid9814/baloot-pilot-tooling/actions/runs/43641297760)
  passed 2,670 tests, 20 selftest checks and 26 E2E seams; merge
  `15b10124d094ea23f540276c34cdc9a44a080eac`.
- Deliveries 4–12 are implemented in #50–#58 and remain subject to final-head
  hosted qualification and GitHub Codex review. The source exception list is
  empty after those splits; this is a static result, not a runtime qualification.
- Delivery 13 extends size enforcement to all shipped text and introduces a new
  256-KiB implementation ceiling. Eleven exact-byte evidence/archive/certificate
  exceptions remain; sealed vendor and generated cmdlink output are separately
  bound to reviewed bytes. No missing repair12 agreement terms are inferred.

## Delivery sequence

| PR | Scope | Completion evidence | Status |
| --- | --- | --- | --- |
| 1 | Roadmap, current status, exact candidate checkout and retained CI identity | Static validation, hosted qualification and Codex review of the final head | Merged #47; qualified/reviewed 8415781 |
| 2 | Split `baloot.sh`; consolidate legacy snapshot cleanup (S2 follow-up) | Snapshot lifecycle tests retain in-use and undecidable files | Merged #48; qualified/reviewed d2c6ebc |
| 3 | Split `sup/owner_telegram.py` and its large tests | Authority, decision application and recovery contracts preserved | Merged #49; qualified/reviewed 9a802e7 |
| 4 | Split `sup/landing.py` and tests; audit trusted-base/source-root propagation | Isolated assembly and refusal/recovery tests; no candidate-selected anchor | PR #50; final hosted qualification/review pending |
| 5 | Split `sup/plan-next.py` | Selection, eligibility and priority behavior preserved | PR #51; final hosted qualification/review pending |
| 6 | Split `sup/plan_evidence.py` | Evidence identity, transient retry and cache behavior preserved | PR #52; final hosted qualification/review pending |
| 7 | Split `sup/agreement_producer.py` and tests | Agreement identity and incomplete/conflicting input refusals preserved | PR #53; final hosted qualification/review pending |
| 8 | Split `sup/isolate.py` and isolation tests | Full hosted isolation regressions; no boundary relaxation | PR #54; final hosted qualification/review pending |
| 9 | Split `watchdog.py` and `sup/health_invariants.py` | Critical health signals and incident identity preserved | PR #55; final hosted qualification/review pending |
| 10 | Split `sup/cmdlink-worker.sh` | Worker execution and generation-identity contracts preserved | PR #56; final hosted qualification/review pending |
| 11 | Split remaining large sync, plan-enforcement and remedy test files | Complete discovery, original assertions and coverage retained | PR #57; final hosted qualification/review pending |
| 12 | Split internals of `sup/tests/e2e/run.py` | One connected scenario and entrypoint; complete current-candidate report | PR #58; final hosted qualification/review pending |
| 13 | Complete S12 size coverage and remaining text debt | New explicit byte policy, other suffixes/extensionless files, physical shipped inventory and exact exceptions | Implemented; new policy and exact exceptions; hosted gates pending |
| 14 | Reconcile debt, update operating documentation and close roadmap | Final-head qualification and review; every remaining exception explicit | Planned |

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
