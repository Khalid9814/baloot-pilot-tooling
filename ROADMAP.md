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
- Eighteen entries in `sup/checks/size-debt.json` still exceed 600 physical
  lines. These are recorded migration exceptions, not permission to grow them.
- Current-head CI results and main branch protection have not been verified
  from this cloud environment: GitHub API inspection returned Forbidden.

## Delivery sequence

| PR | Scope | Completion evidence | Status |
| --- | --- | --- | --- |
| 1 | Roadmap, current status, exact candidate checkout and retained CI identity | Static validation, hosted qualification and Codex review of the final head | In progress |
| 2 | Split `baloot.sh`; consolidate legacy snapshot cleanup (S2 follow-up) | Snapshot lifecycle tests retain in-use and undecidable files | Planned |
| 3 | Split `sup/owner_telegram.py` and its large tests | Authority, decision application and recovery contracts preserved | Planned |
| 4 | Split `sup/landing.py` and tests; audit trusted-base/source-root propagation | Isolated assembly and refusal/recovery tests; no candidate-selected anchor | Planned |
| 5 | Split `sup/plan-next.py` | Selection, eligibility and priority behavior preserved | Planned |
| 6 | Split `sup/plan_evidence.py` | Evidence identity, transient retry and cache behavior preserved | Planned |
| 7 | Split `sup/agreement_producer.py` and tests | Agreement identity and incomplete/conflicting input refusals preserved | Planned |
| 8 | Split `sup/isolate.py` and isolation tests | Full hosted isolation regressions; no boundary relaxation | Planned |
| 9 | Split `watchdog.py` and `sup/health_invariants.py` | Critical health signals and incident identity preserved | Planned |
| 10 | Split `sup/cmdlink-worker.sh` | Worker execution and generation-identity contracts preserved | Planned |
| 11 | Split remaining large sync, plan-enforcement and remedy test files | Complete discovery, original assertions and coverage retained | Planned |
| 12 | Split internals of `sup/tests/e2e/run.py` | One connected scenario and entrypoint; complete current-candidate report | Planned |
| 13 | Complete S12 size coverage and remaining text debt | Agreed byte ceilings, other suffixes/extensionless files and shipped-file inventory enforced with regression coverage | Planned |
| 14 | Reconcile debt, update operating documentation and close roadmap | Final-head qualification and review; every remaining exception explicit | Planned |

PR 1 establishes the baseline. PRs 2–4 handle control paths; PRs 5–10 handle the
remaining modules. PRs 11–13 follow the relevant module splits. PR 14 closes
the plan only after the required evidence exists. Rebase or merge current main
through ordinary reviewed development and requalify each changed head. Do not
infer completion from file movement or a passing syntax check.

## Required gates for every PR

1. Preserve entry paths and behavior unless a behavioral change is explicitly
   scoped. Retain extraction/contract evidence and all existing assertions.
2. Keep cloud work to development, review and static checks. Runtime execution
   belongs to the existing GitHub-hosted qualification workflow. Do not weaken
   isolation or run application/tests outside the required boundary.
3. Require completed provisioning, selftest and E2E for the exact final candidate
   SHA, with retained identity and logs. Historical successes do not transfer.
4. Obtain Codex review of the same final head with no unresolved error findings.
   Fix findings, rerun required checks and renew review after changes. Never
   merge merely because implementation is finished or an older review passed.
5. Do not grow the frozen size exceptions, reduce assertions or turn failures
   into skips. Preserve the sealed `companion/` vendor sources; any provenance
   migration requires its own owner-approved scope.
6. Do not start the live pilot, import production state/secrets, call paid models,
   deploy or change security settings during this work.

Repository administration must separately verify that main requires
`Pilot selftest and E2E`, reviewed changes and protection against unreviewed
updates. A workflow change cannot establish those settings. Record any access
blocker and leave merge blocked rather than claiming the gate was verified.
