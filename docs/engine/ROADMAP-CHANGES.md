# Roadmap changes

Audit date: 2026-12-01. Source and test anchors refer to `origin/main`
at `8bb7380`. PR status comes from the supplied local snapshot and
merge commits were checked in Git. Test files were read for coverage.

## Item changes

For Phase 0, old status comes from `PHASE0-STATUS.md`. The shared plan
had no status column. `Unstated` means the prior document listed the
item without an implementation status.

| Item | Old status | New status | Evidence / remaining acceptance |
| --- | --- | --- | --- |
| P0-01 | BLOCKED | BLOCKED | `docs/engine/repair12-unit-files.json` is absent. Tracker #1 and the source map are needed for A2-15, A3-21, A2-20 and the A2-16 disposition. |
| P0-02 | DONE | DONE | #146 (`0a6e691`). `sup/checks/baloot_wiring_revision.py:106` validates the historical source revision. `sup/tests/test_baloot_review_batch_sources.py:82` and `:98` cover valid and invalid history. |
| P0-03 | DONE | DONE | #404. `sup/checks/baloot_wiring_revision.py:229` verifies generic declarations. `sup/tests/test_baloot_declared_revisions.py:54`, `:59`, and `:115` cover unknown members, mismatched pins and missing history. |
| P0-04 | PARTIAL | BLOCKED | `sup/plan_completion.py:556` is the live path. The supervisor decision record notes the missing #1728 source and the hold. |
| P0-05 | PARTIAL | BLOCKED | `sup/plan_completion.py:556` and `sup/tests/test_plan_completion_input_bounds.py:38` exercise the current path. Exact historical evidence and positive end-to-end replay remain blocked by P0-04. |
| P0-06 | DONE | DONE | #387/#395. `sup/prep/publication.sh:123` rechecks the staged and remote head. `sup/tests/test_initial_push_target.py:121`, `:141`, and `:242` cover push order, stale heads and repair staging. |
| P0-07 | NEEDS RE-AUDIT | PARTIAL | #83 (`48e4668`) delegates credit at `sup/env-credit.sh:14` and stores separate receipts at `sup/repair_lifecycle/regate.py:23` and `:57`. `sup/tests/test_audit8_b8_credit.py:57` preserves the original pair at credit time, then replaces the transcript for re-gate. `sup/prep/primary-evidence.sh:59` publishes the fresh pass to the original path. Retain the original pair through fresh re-gate and test that production path. |
| P0-08 | PARTIAL | PARTIAL | #486/#541/#577. `sup/primary_evidence_parts/evidence.py:232` publishes indexed inputs and `sup/primary_evidence_parts/index.py:59` handles conflict pairs. `sup/tests/test_primary_evidence_index.py:68` and `sup/tests/test_primary_evidence_rows.py:149` cover split publication and conflict retention. Install, transfer, lock and replay integration remain. Draft #558 is open. |
| P0-09 | DONE | DONE | #488. `sup/prep/writer-verification.sh:177`–`:219` retains assembly refusal separately. `sup/tests/test_writer_verification_assembly_refusal.py:208` covers the real assembler refusal. |
| P0-10 | BLOCKED | BLOCKED | #79 is diagnostic groundwork (`sup/ci/repair12/pr-79.json:1`). Recover the second incident before binding the frozen inputs to replay and refusal receipts. |
| P0-11 | DONE | DONE | #424. `sup/publication_fence.py:22` runs the fenced mutation. `sup/tests/test_publication_fence_lifecycle.py:40` and `:142` cover per-PR exclusion and shared-budget exhaustion. |
| P0-12 | DONE | DONE | #460/#492/#500. `sup/claim_outcomes/__init__.py:240` and `:334` track wake and mirror outcomes. `sup/tests/test_p0_12_claim_escalation_outcomes.py:242` and `sup/tests/test_p0_12c_escalation_reconciliation.py:143` cover distinct reasons and wake recovery. Decision 49 holds transport follow-up issue #503. |
| P0-13 | PARTIAL | PARTIAL | #626. `sup/light_gate_policy.py:70` and `sup/tests/test_light_gate_policy_receipt.py:59` cover the receipt and authority changes. `gate-summary.sh:211` and `sup/light-gate-sync.sh:49` still resolve policy separately. |
| P0-14 | PARTIAL | PARTIAL | `gate.sh:172` consults owner authority and `mergegate.sh:144` still uses the legacy `github-ci-only` marker. #626 supplies the receipt API and its tests at `sup/tests/test_light_gate_policy_receipt.py:43`. Migrate both callers and test marker invalidation. |
| P0-15 | DONE | DONE | #219 (issue #213). `sup/disposition/record.py:17` validates typed completed dispositions. `sup/tests/test_disposition_record.py:79` and `:109` cover mismatched custody and pending completion. |
| P0-16 | DONE | DONE | #231 (issue #228). `sup/state-check.sh:47` checks typed custody before invoking unhold. `sup/unhold.sh:114` refuses an unbound pending release. `sup/tests/test_state_check_disposition.py:122` and `:176` cover missing proof and a second open incident. |
| P0-17 | DONE | DONE | #391/#414 (issues #388/#410). `sup/claim_snapshot.py:287` and `:294` provide leased operations. `sup/tests/test_claim_snapshot_cli.py:51` and `:70` cover the real lease lifecycle and refusal. |
| P0-18 | PARTIAL | IN FLIGHT | #440 wired prep at `sup/prep/claims.sh:276`. `sup/tests/test_claim_snapshot_cli.py:51` covers the lease interface. The open snapshot lists #629 for the remaining consumers. Fixture-only #634 is its separate prerequisite. |
| P0-19 | DONE | DONE | #152 (issue #151). `sup/review-batch.sh:70` routes review sources through the retention helper. `sup/tests/test_review_batch_sources.py:62` covers immutable retained bytes. |
| P0-20 | PARTIAL | PARTIAL | #427/#429. `sup/review_batch/ledger.py:373` validates ledger receipts and `sup/tests/test_review_batch_findings.py:83` covers pending sources. `sup/review-batch.sh:81`–`:101` still combines and clears a timed-out batch without the typed receipt. Finish 20b2 live wiring and completion checks under the 2026-12-01 owner decision. |
| P0-21 | NOT STARTED | NOT STARTED | `sup/review-batch.sh:84` and `:90` use 12/6 KB source caps. `sup/prep/review.sh:82` limits a projection to 8 KB. No merged consumer receipt slice or test was found. |
| P0-22 | DONE | DONE | #86 (`949111e`) and historical #41 (`b5a8768`). `sup/continuation_record.py:40` and `sup/watchdog_parts/cycling.py:66` use the verified allowance. `sup/tests/test_watchdog_continuation_incidents.py:38` and `:59` cover denominator and supersession. |
| P0-23 | PARTIAL | DONE | #479/#625. `sup/owner_telegram_parts/continuation.py:41` defers missing generation dependencies. `sup/tests/test_scope_release_retry.py:61` drives unavailable/restored dependencies through polling and recovery. |
| P0-24 | PARTIAL | PARTIAL | #221. `sup/owner_telegram_parts/correction.py:74` checks a correction reply. `sup/tests/test_owner_question_correction.py:126` and `:277` cover fixture correction and recovery. Historical answer bytes and full remedy replay remain. |
| P0-25 | PARTIAL | DONE | `sup/owner_channel.py:52` and `:104` still have callback and free-text classifiers. Open PR #630 is the canonical answer registry. Queue entry is recorded at the supervisor decision record. Update 2026-12-01: #630 merged through the merge queue (supervisor-supplied). |
| P0-26 | PARTIAL | PARTIAL | #155 and historical #38. `sup/owner_continuation.py:62`–`:79` recovers a sent intent and refuses uncertain delivery. `sup/tests/test_continuation_delivery_recovery.py:21` and `:43` cover pre-intent failure and no replay. `sup/owner_telegram_parts/polling.py:65` writes a generic refusal audit. A persistent uncertainty alert and full caller-path coverage remain. |
| P0-27 | PARTIAL | PARTIAL | `prep.sh:121` binds owner continuation to the lifecycle incident. #83 binds the credit to an evidence run at `sup/repair_lifecycle/regate.py:40`. `sup/tests/test_audit8_b8_credit.py:57` covers that run. A single identity and freshness check across entry and credit remains. |
| P0-28 | DONE | DONE | #406/#417/#443/#452. `sup/prep/scope_delivery.py:29` delivers canonical scope asks directly. `sup/tests/test_p0_28_scope_delivery.py:45` and `:189` cover dispatch and the repair caller. |
| P0-29 | PARTIAL | DONE | #591. `sup/owner_telegram_parts/state.py:75` derives persisted phases. `sup/tests/test_p0_29_operation_state.py:146` covers pending deadlines. Open #632 is the stalled-alert slice. Update 2026-12-01: #632 merged through the merge queue (supervisor-supplied). |
| P0-30 | PARTIAL | PARTIAL | #163 revised `sup/owner-telegram.md`. The guide still marks A3-06 open at `sup/owner-telegram.md:94` after #625. Refresh the affected paths and retain the offline fixture review receipt. |
| P0-31 | BLOCKED | BLOCKED | #119/#143 prove host tagging in `sup/tests/test_central_host_identity.py:42`. `prep.sh:76` still uses the existing SSH command. The deployment mapping and exact owner-grant callsite need acceptance under the 2026-11-21 decision. |
| P0-32 | PARTIAL | PARTIAL | #440 routes the leased read through `sup/prep/claims.sh:279`, while remote claim at `sup/prep/claims.sh:89` still relies on the legacy SSH command. `sup/tests/test_central_host_identity.py:42` covers host tagging. The remote claim identity contract and test remain. |
| P0-33 | BLOCKED | BLOCKED | `sup/prep/claims.sh:19` sends remote lifecycle operations via the existing SSH command. #119/#143 address host tagging. Lifecycle transport scope and the owner-approved mapping remain unresolved. |
| P0-34 | DONE | DONE | #419/#431. `sup/claim_snapshot.py:462` applies the snapshot against the observed baseline. `sup/tests/test_claim_snapshot_recovery.py:120` covers interrupted install and recovery. |
| P0-35 | PARTIAL | PARTIAL | #500 reconciles mirror outcomes. `sup/prep/mirror-escalation.sh:20`–`:29` still issues separate writes and checksum verification. `sup/tests/test_p0_12c_escalation_reconciliation.py:336` covers digest mismatch. The atomic publication contract, central dispatcher route and race/refusal tests remain. The owner approved option A (one published generation, atomic manifest pointer, dedicated central command); the spec is in progress. |
| P0-36 | DONE | DONE | #385/#546. `sup/decision-sync.sh:11`–`:18` separates central and worker roots. `sup/tests/test_decision_sync_roots.py:101` is the two-root test and `sup/tests/test_decision_sync_central_flag_set.py:13` covers central publication. |
| P0-37 | DONE | DONE | #75 (`f5e8259`, changes `ac80414` and `bf845e6`). `sup/code_generation.py:240` selects pinned tool roots. `sup/tests/test_worker_tools_root.py:56`, `:87`, and `:119` cover isolation, working-directory change and refusal. |
| P0-38 | PARTIAL | PARTIAL | #75/#80. The rewrite lives in `sup/code_generation.py:60`–`:71`. `sup/tests/test_generation_content_identity.py:41` covers the transformed generation. R3 needs a migration that keeps existing installed generations usable and updates the worker wiring. The owner approved option D (optional raw launcher, no layout marker, `_layout` retained); the first PR is contract and tests only and the spec is in progress. |
| P0-39 | DONE | DONE | #518 extracted `sup/state_generation_parts/policy.py:8` and retained wrappers at `sup/state_generation.py:33`. `sup/tests/test_state_generation_parts_compat.py:24` and `:581` cover policy parity and the extraction receipt. |
| P0-40 | PARTIAL | DONE | `sup/state_generation.py:139` exposes the PR revision and `:224` handles installation. `sup/tests/test_state_generation_install_recovery.py:72` covers local recovery. Open #633 is the integrated two-host acceptance slice. Update 2026-12-01: #633 merged through the merge queue (supervisor-supplied). |
| P0-41 | DONE | DONE | #407. `sup/primary_evidence_parts/__init__.py:10` and `:19` provide the registry and validator. `sup/tests/test_primary_evidence_producer_registry.py:26` and `:49` cover all kinds and malformed receipts. |
| P0-42 | PARTIAL | PARTIAL | `sup/primary-evidence.sh:7`–`:14` mirrors only the legacy evidence pair. #407 and `sup/tests/test_primary_evidence_producer_registry.py:26` prove registry coverage. Durable all-type consumption and refusal tests remain. |
| P0-43 | PARTIAL | PARTIAL | #392/#450. `sup/landing_parts/assembly.py:25` checks companion closure and `sup/tests/test_landing_closure_bundle.py:50` covers a missing dependency. `sup/cmdlink-worker.sh:389` retains the single-file path. Fail-closed pre-install validation on that path and the worker bundle remains. |
| P0-44 | DONE | DONE | #472. `sup/decision_inventory.py:317` takes the matching receipt snapshot. `sup/tests/test_p0_44_owner_evidence_transport.py:202` and `:276` cover real sync transport and refusal without a matching receipt. |
| P0-45 | PARTIAL | PARTIAL | #501/#506/#514/#534/#620. `sup/owner_worker/rollout.py:193` and `sup/tests/test_p0_45r_rollout_record.py:89` validate the receipt and recovery refusal. PR4a-2 must propagate `--state` under the 2026-12-01 decision. PR3b-2, PR4b and verified cutover remain. Superseded draft #484 is still open, pending owner closure. |
| P0-46 | PARTIAL | PARTIAL | `sup/state_generation.py:76` and `:267` use custody observations. #541 extracted custody with parity coverage (`sup/tests/test_state_generation_custody_extraction.py`). The install path still needs a central snapshot, typed marker identity/freshness and persisted deferrals. |
| P0-47 | DONE | DONE | #218. `sup/code_generation.py:251`–`:264` derives both identities from the payload. `sup/tests/test_generation_content_identity.py:98` changes the surrounding source and verifies retained capture identity. |
| P0-48 | PARTIAL | PARTIAL | #482/#530/#617. `sup/release_bundle/pack_release.py:153` and `sup/tests/test_p0_48b_cmdlink_payload.py:42` cover single capture. `sup/checks/size_inventory.py:142` and `sup/tests/test_size_revision_grant.py:186` cover trusted grants. `sup/cmdlink-worker.sh:171` still needs pack/install and successor receipt wiring. |
| P0-49 | PARTIAL | PARTIAL | #220/#364. `sup/decision_inventory.py:204` supplies a verified view, `sup/claim_snapshot.py:60` consumes it and `sup/tests/test_decision_inventory_view.py:167` guards a failed pull. `sup/state_generation.py:177` reads a transfer receipt, which does not establish decision-view wiring there. Issue #237 tracks the remaining consumer work. |
| P0-50 | DONE | DONE | #199. `sup/state_generation.py:265` recovers the durable install set and `:362` applies it. `sup/tests/test_state_generation_install_recovery.py:72` and `:138` cover mid-install failure and a newer write. |
| P0-51 | DONE | DONE | #445/#448. `sup/lessons/recovery.py:277` and `:282` recover pending publications. `sup/tests/test_p0_51_lesson_recovery.py:203` and `:420` exercise durable boundaries and generated-reader locking. |
| P0-52 | NOT STARTED | NOT STARTED | `sup/cmdlink-worker.sh:9` has individual transport timeouts and `:433` writes a heartbeat. The A4-17 shared budget/reserve and replay clauses have no matching merged implementation or test. |
| P0-53 | DONE | DONE | #201. `sup/sync_result.py:140` reads bounded retained receipt history. `sup/tests/test_repair12_sync_receipt_history.py:53`, `:209`, and `:221` cover persistence, exact recovery and corrupt-chain refusal. |
| P0-54 | NOT STARTED | NOT STARTED | `sup/cmdlink-worker.sh:174` and `:194` run sync. #450 and `sup/tests/test_cmdlink_extraction.py:183` verify bundle identity. No merged installed-protocol agreement or corresponding update/state-only coverage was found. |
| P0-55 | DONE | DONE | #134/#150. `watchdog.py:228` calls the host-capacity detector. `sup/tests/test_host_capacity_watchdog.py:38`, `:45`, and `:55` cover fresh, stale, malformed and missing peer data. |
| P0-56 | BLOCKED | DONE | #157 (`74fd2f9`). Recovered scopes are in the repair12 open-units tracker. `sup/LANDING-operations.md:104`, `:113`, `:116`, and `:183` cover expected quarantine, owner-hold trust, CRIT and live-recovery status. `sup/LANDING.md:20` covers central replicas and retained losing bytes. Related transport coverage is in `sup/tests/test_repair12_b4_sync.py:30`. |
| P0-57 | SUPERSEDED | SUPERSEDED | #393/#408 provide the Task GO protocol in `sup/task_close/go.py:147`. #436 adds terminal reconciliation in `sup/task_close/close.py:231`. The literal rename no longer applies. |
| P0-58 | DONE | DONE | #393/#408. `sup/task_close/go.py:147` and `:203` implement issue/finish. `sup/tests/test_task_close_go_issue_finish.py:43`, `:63`, and `:90` cover binding, replay and retry. |
| P0-59 | DONE | DONE | #436. `sup/task_close/close.py:231` reconciles terminal events. `sup/tests/test_task_close_terminal.py:167`, `:181`, and `:248` cover uncertainty, completed close and restart. |
| P0-60 | NOT STARTED | NOT STARTED | #470 calls the close CLI only in the merge slot at `sup/baloot/active-slot.sh:41`. Prep has no terminal-close callsite or corresponding integration test. |
| P0-61 | DONE | DONE | #459/#465/#470/#476. `sup/baloot/active-slot.sh:41` closes the Task lease before accounting. `sup/tests/test_p0_61_merge_slot_task_close.py:129` and `:188` cover refusal and one-time accounting. |
| P0-62 | DONE | DONE | #462. `sup/plan_next_parts/live.py:215` and `:262` reconcile on plan selection. `sup/tests/test_task_close_consumers.py:198` and `:233` cover admission and read-only modes. The supervisor narrowed the item to selection in the supervisor decision record. |
| P0-63 | NOT STARTED | NOT STARTED | `sup/task_close/cli.py:10` has no explicit Suknana refusal, and `sup/task_close/close.py:231` does not establish one. No merged worker-refusal slice or test was found. |
| P0-64 | DONE | DONE | #148. `sup/host_capacity/freshness.py:27` and `sup/tests/test_host_capacity_freshness.py:145` cover a bad state root. Related checks are at `sup/tests/test_central_host_identity.py:51` and `sup/tests/test_task_close_locked_guards.py:38`. |
| P0-65 | DONE | DONE | #467. `sup/owner_telegram_parts/clarification.py:215` serves the request CLI. `sup/tests/test_agreement_question_clarification.py:114` and `:187` cover answered-parent clarification and authentication. |
| P0-66 | DONE | DONE | #458. `sup/owner_telegram_parts/continuation.py:31` and `:117` require literal approval. `sup/tests/test_owner_continuation_decision_grammar.py:89` and `:106` cover exact approval and alias refusal. |
| P0-67 | DONE | DONE | #455. `sup/baloot/active-slot.sh:64` removes the closed PR markers. `sup/tests/test_baloot_active_slot_closed_prune.py:23` proves removal. |
| P0-68 | DONE | DONE | #496. `sup/owner_telegram_parts/polling.py:201` selects work classes. `sup/tests/test_owner_telegram_polling_concurrency.py:70` and `:98` cover per-PR progress and blocked continuations. #497 adds a separate test publication gate. |
| P0-69 | CLOSED-EMPTY | CLOSED-EMPTY | Owner decision 29 is recorded at the supervisor decision record. The slot has no assigned acceptance, implementation or test. |
| P0-70 | CLOSED-EMPTY | CLOSED-EMPTY | Owner decision 29 is recorded at the supervisor decision record. The slot has no assigned acceptance, implementation or test. |
| P1-01 | Unstated | BLOCKED | `docs/engine/PHASE0-STATUS.md` records open repair12 work. No post-Phase-0 H0 freeze is recorded. |
| P1-02 | Unstated | BLOCKED | `docs/engine/SHARED-PILOT-PLAN.md:83` calls for the audit. The tracked tree and merge history contain no `docs/engine/audit13/` report or prompt set. |
| P1-03 | Unstated | BLOCKED | `sup/ci/repair12/README.md:6` records the scope of historical source qualification. No frozen-head audit13 findings or zero-blocker report is available. |
| P1-04 | Unstated | PARTIAL | `sup/kpi.sh:15`–`:21` counts historical zero-fix merges. The requested `sup/metrics/firstpass.py` implementation and a regression for excluding conflict-only rounds were not found. |
| P1-05 | Unstated | DONE | #240. `sup/engine/tooling-pilot.sh:79` and `sup/engine/diff_size.py:303` write task metrics. `sup/tests/test_tooling_pilot_metrics.py:37` and `:86` cover duration and checked-diff counts. #442 retained the metrics with the updated cap measurement. |
| P1-06 | Unstated | BLOCKED | `sup/LANDING.md` describes guarded landing. The post-audit baseline age, matching devtools and 13-generation inventory have no current offline receipt. |
| P1-07 | Unstated | BLOCKED | #50 and #58 qualify historical tooling. `sup/landing.py:354` and `:371` expose dry-run and check-live. `sup/tests/test_round6_sync_landing.py:148` covers output and runtime receipt matching. The post-audit live landing remains gated by P1-06. |
| P1-08 | Unstated | BLOCKED | `docs/engine/SHARED-PILOT-PLAN.md:83`–`:91` ties the planned resume to clean audit and landing. No completion receipt for the pilot, timers, one slot and last unhold is available. |
| P1-09 | Unstated | BLOCKED | `sup/kpi.sh:21` provides the older metric. The P1-08 resume, P1-04 cohort and the 48-hour run receipt are outstanding. |
| P1-10 | Unstated | UNVERIFIED | `sup/LANDING-operations.md:183` records the retained hold and historical recovery boundary. It does not establish the requested outside-sandbox product reproduction. |
| P2-01 | Unstated | NOT STARTED | #90 added v1 compatibility coverage at `sup/tests/test_pilot_profile.py:43`. No `sup/tests/engine_parity/` harness or merged equivalent covers both required outputs. |
| P2-02 | Unstated | PARTIAL | #90. `sup/engine/pilot_profile.py:40` parses v1 scalar files and `:80` defaults the selected profile. `sup/tests/test_pilot_profile.py:101` covers v1 refusals. The v2 JSON policy, schema and no-default identity coverage remain. |
| P2-03 | Unstated | PARTIAL | #90. `profiles/baloot-platform.env:4` and `sup/tests/test_pilot_profile.py:43` retain v1 constants. The v2 profile and complete constants-parity test remain. |
| P2-04 | Unstated | PARTIAL | #90. `sup/engine/pilot-profile.sh:8` exports validated values and `sup/tests/test_pilot_profile.py:126` covers shell export. `sup/engine/tooling-pilot.sh:25` consumes it. Prep and merge runtime adoption remains. |
| P2-05 | Unstated | NOT STARTED | #119/#143 cover explicit unit host labels in `sup/tests/test_central_host_identity.py:42`. `sup/prep/claims.sh:5` still supplies a central-host fallback. No profile-driven removal slice or coverage was found. |
| P2-06 | Unstated | PARTIAL | #90/#97. `tracker.py:24` and `sup/ciminutes.py:15` load the repo from a profile. `sup/tests/test_pilot_profile.py:52` covers selected profiles. `governor.py:26` still pins a product path and runtime/prompt/host literals remain. |
| P2-07 | Unstated | NOT STARTED | #404 provides an individual verifier at `sup/checks/baloot_wiring_revision.py:229`, covered by `sup/tests/test_baloot_declared_revisions.py:54`. No `sealed-registry.json`, generic `seal.py` commands or corresponding test exists. |
| P2-08 | Unstated | NOT STARTED | `sup/checks/function_extraction.py:25` directly compares `ast.dump` with the retained signature. No cross-version normalizer or 3.12/3.13 parity evidence was found. |
| P2-09 | Unstated | PARTIAL | `sup/engine/hooks.py`, `sup/tests/test_project_hooks.py`, and `projects/_template/module.json` provide the trusted hook loader, boundary tests, and template manifest. Instantiated project manifests remain absent. |
| P2-10 | Unstated | PARTIAL | `sup/engine/hooks.py` and `sup/tests/test_project_hooks.py` provide the shared hook contract and module tests. Project-specific `projects/baloot/hooks/` adapters remain absent. |
| P2-11 | Unstated | NOT STARTED | `sup/selftest.sh` still uses the repository test layout and `sup/tests/` holds the common suites. No `projects/baloot/tests/` or split-discovery change was found. |
| P2-12 | Unstated | PARTIAL | #227. `sup/code_generation.py:25` defines the sets and `sup/tests/test_gitignore_runtime_members.py:73` checks drift against `.gitignore`. The tracked file is maintained directly. Option B's generator is missing. |
| P2-13 | Unstated | NOT STARTED | The current units are tracked under `units/`, and `sup/landing.py:332` covers Baloot generation activation. No `sup/engine/install.py`, renderer templates or byte-parity test was found. |
| P2-14 | Unstated | NOT STARTED | `governor.py:26` pins the product root and `:87` falls back to it. No profile binding or matching test was found. |
| P2-15 | Unstated | PARTIAL | #97. `tracker.py:24` reads the repository from the profile, tested at `sup/tests/test_pilot_profile.py:52`. `tracker.py:25` still pins the issue and `sup/engine/pilot_profile.py:18` has no requested v2 governance keys. |
| P2-16 | Unstated | NOT STARTED | `sup/engine/pilot_profile.py:18` defines only the existing scalar contract. No merged profile matcher or test covers owner-reserved, high-risk, immutable and held path classes together. |
| P2-17 | Unstated | PARTIAL | `sup/baloot/active-slot.sh:345` hard-codes SHA-bound REST squash. `sup/engine/pilot_profile.py:18` defines no transport or method keys. Profile selection and its regression coverage remain. |
| P2-18 | Unstated | PARTIAL | #101 adds an optional channel name at `sup/engine/pilot_profile.py:67`, tested at `sup/tests/test_pilot_profile.py:78`. `baloot.sh:42` and `sup/owner_telegram.py:35` still use fixed configuration paths. |
| P2-19 | Unstated | SUPERSEDED | #434 records decision 14. #442 enforces the replacement caps in `sup/engine/diff_size.py:277` with boundary tests at `sup/tests/test_diff_size.py:57`, `:95`, and `:117`. |
| P2-20 | Unstated | NOT STARTED | `git ls-files 'sup/patch-*.py'` lists 92 paths at the audit head. No deletion batch or reachability record was found. |
| P2-21 | Unstated | NOT STARTED | The audit tree has the proposal and seal guide. No `docs/engine/ENGINE.md`, `PROFILE.md` or `MODULES.md` or merged equivalents were found. |
| P2-22 | Unstated | NOT STARTED | `sup/prep/workload-admission.sh:21` still configures the companion SSH command inline. No merged profile-backed host configuration or corresponding test was found. |
| P2-23 | Unstated | UNVERIFIED | The old plan lists four estimated batches. No item-to-PR map or acceptance description was available. |
| P2-24 | Unstated | DONE | #433/#491/#513/#526. `LIBRARIES.md:32` and `sup/engine/library_gate.py:182` define and bind admissions. `sup/tests/test_tooling_library_gate.py:124` and `:342` cover dependency requests and pre-writer refusal. Direct-round candidate checks are covered at `sup/tests/test_tooling_direct_round.py:587`. |
| P2-25 | Unstated | NOT STARTED | `LIBRARIES.md:10` names documentation sources and `rules/library-docs.md` describes receipts. No tooling-specific local docs index, writer mount or profile key with a corresponding test was found. |
| P3-01 | Unstated | PARTIAL | #72. `sup/baloot/active-slot.sh:99` starts draft-first CI and `sup/ci_contract.py:55` records server Ready time. `sup/tests/test_issue19_ready.py:68` and `:114` cover recovery. Aqar rollup parity and the profile-gated core flow remain. |
| P3-02 | Unstated | PARTIAL | `sup/prep/publication.sh:16` and `mergegate.sh:130` already retain exact-input or PR/main-bound passes. #333/#344 harden the receipt inputs, tested at `sup/tests/test_record_gate_pass_input_bounds.py:155`. The shared D0005/6/9/16 key, before/after identity parity and in-session host reuse are outstanding. |
| P3-03 | Unstated | PARTIAL | `mergegate.sh:28` and `:91` enforce exact-head review and fresh checkout. `sup/tests/test_merge_slot_required_checks.py` covers existing CI checks. The nightly scan requirement is explicitly unimplemented in this path at `mergegate.sh:219`. Port the complete Aqar ordering and scan freshness gate. |
| P3-04 | Unstated | PARTIAL | #500. `sup/wake-supervisor.sh:42` reads the session from state and `:51` deduplicates delivery. `sup/tests/test_p0_12c_escalation_reconciliation.py:143` covers uncertain wake recovery. The profile-gated push-to-fallback flow remains. |
| P3-05 | Unstated | DONE | #92. `gate-summary.sh:11`–`:22` implements the bounds and `:166` writes the writer summary. `sup/tests/test_gate_summary_pipefail.py:25` and `:39` cover 200 lines, outcome classification and 15/25-line excerpts. |
| P3-06 | Unstated | BLOCKED | No E01–E15 registry is identified in the supplied source. Section C records its absence in Aqar source at planning time. The planned port is conditional on the live inventory. |
| P3-07 | Unstated | PARTIAL | `sup/ci-feedback.sh:28`–`:46` records recurring failure and checks GitHub status. The outage check follows the recurring-defect path. Aqar learned-fix staging and outage coverage before classification remain. |
| P3-08 | Unstated | PARTIAL | `autoreview/cloud/system.md:1` is a file-based review prompt. `sup/prep/implement-task.sh:18` still contains inline writer instructions. Remaining prep and review/gate prompts need the common loader and digest checks. |
| P3-09 | Unstated | PARTIAL | `heavy.sh:10`–`:18` polls two existing locks. `companion/devtools/tests/test_heavy.py` covers existing heavy execution. The listed Aqar scheduling policy and parity coverage remain. |
| P3-10 | Unstated | PARTIAL | `mergegate.sh:176` uses Baloot overlap handling and `sup/tests/test_overlap_hunks.py:52` covers disjoint hunks. The shared queue fairness/classifier contract remains, including F-10's max-wait decision. |
| P3-11 | Unstated | PARTIAL | `governor.py:62`–`:81` implements fixed thresholds and a three-tick cooldown. `sup/tests/test_audit8_b7_governor.py:47` covers those transitions. The profile-backed Aqar timing table remains. |
| P3-12 | Unstated | PARTIAL | #42. `sup/baloot/merge-journal.sh:39`–`:50` reconciles a PR/head association after ambiguous transport. `sup/tests/test_ambiguous_merge_accounting.py:15` covers recovery before slot accounting. The shared durable queue and replay of post-merge operations remain. |
| P3-13 | Unstated | PARTIAL | `sup/ghwrap.sh:9`–`:39` caches provider reads with a default of 60 seconds. `sup/gh-status.sh:12`–`:17` detects an outage. The requested shared snapshot/TTL contract and its regression coverage remain. |
| P3-14 | Unstated | PARTIAL | `sup/merge_slot.py:338` refuses unresolved or unreadable threads. Current cloud and merge paths lack verified parity for the shared PASS-to-CHANGES transition and the `local-cli` transport. |
| P3-15 | Unstated | PARTIAL | #97/#619. `sup/kpi.sh:22`–`:29` counts gate and repair events. `sup/ciminutes.py:19` handles CI pagination, tested by `sup/tests/test_ciminutes_gh_failure.py`. An integrated cohort with bot latency and round-cause metrics remains. |
| P3-16 | Unstated | DONE | #288. `sup/ci/network_meter.py:87` reads bound proxy evidence. `sup/tests/test_network_meter_accounting.py:332` exercises the real isolated proxy and meter CLI. The Aqar host measurement is a separate prerequisite for P4-08. |
| P3-17 | Unstated | PARTIAL | `sup/plan_next_parts/live.py:19` reads existing priority/dedicated queues and `sup/queue_readiness.py:61` retains held reasons. The common queue grammar and project successor hook remain. |
| P3-18 | Unstated | NOT STARTED | `sup/engine/pilot_profile.py:26` lists existing profile options. No merged profile wiring or approved enablement receipts were found for all four ports. |
| P3-19 | Unstated | UNVERIFIED | No filed finding list, specific implementation or test receipt is mapped to the three estimated batches. |
| P4-00 | Unstated | PARTIAL | Shared plan §F records the F-2 through F-5 owner answers. The measurements needed for F-9 are outside the available evidence. |
| P4-01 | Unstated | UNVERIFIED | No offline copy or Aqar merge inventory supplies the live tree, timer, configuration, or sandbox evidence for this item. |
| P4-02 | Unstated | UNVERIFIED | No Aqar merge ledger, source branch or parity results are present for this item. The scope depends on P4-01. |
| P4-03 | Unstated | UNVERIFIED | The Aqar freeze is an owner/host action. The supplied repository and merge snapshot cover Baloot tooling. |
| P4-04 | Unstated | NOT STARTED | Only Baloot profiles appear under `profiles/`. `sup/engine/pilot_profile.py:18` defines the current contract. No Aqar profile or validation suite is present. |
| P4-05 | Unstated | NOT STARTED | No `projects/aqar/` module or merged equivalent was found. P2-09 and Aqar source reconciliation are prerequisites. |
| P4-06 | Unstated | PARTIAL | `sup/baloot/active-slot.sh:312` has a merge-approval switch and `mergegate.sh:304` writes exact-head review receipts. Aqar rules mode, all-slot pause, deleted-file backup and ported caps, self-triage and required-check semantics still need shared wiring/parity. |
| P4-07 | Unstated | NOT STARTED | The connected Baloot suite is under `sup/tests/e2e/`. No Aqar adapter, `projects/aqar/tests/` or transfer of its source CI suites was found. |
| P4-08 | Unstated | PARTIAL | `sup/prep/setup.sh:9` constrains Baloot ports and `:21` uses a dependency cache. #288 adds an isolation meter. Aqar port configuration, cache/adapter parity and the measured F-9 network policy remain. |
| P4-09 | Unstated | PARTIAL | `sup/shadow.sh:11` suppresses Baloot writes and records shadow output. `sup/tests/test_audit8_shadow_writer.py:16` covers its writer boundary. The shared profile switch and Aqar-log verdict/escalation/choice comparator remain. |
| P4-10 | Unstated | UNVERIFIED | No Aqar runtime records are present. The owner-approved F-11 duration and verdict, escalation and selection checks must be evidenced. |
| P4-11 | Unstated | NOT STARTED | Existing Baloot landing tooling in `sup/landing.py:332` is groundwork. No cutover adapter, single-engine test, or Aqar `RUNBOOK.md` was found. |
| P4-12 | Unstated | BLOCKED | Shared plan §F records F-2 approval. No Aqar ruleset change receipt or `profiles/aqar/` change was available. |
| P4-13 | Unstated | UNVERIFIED | No Aqar host state or cutover evidence was supplied. P4-10 and P4-11 are the plan prerequisites. |
| P4-14 | Unstated | UNVERIFIED | No finding-to-PR mapping or coverage records were available for the estimated follow-ups. |
| P5-01 | Unstated | PARTIAL | `projects/_template/module.json` provides the project manifest template. The third-project onboarding fixture and acceptance remain. P2-09 is the dependency. |
| P5-02 | Unstated | NOT STARTED | No `sup/engine/install.py` or install/doctor regression suite was found. The P2-13 renderer remains outstanding. |
| P5-03 | Unstated | NOT STARTED | `sup/tests/e2e/run.sh` starts the existing connected Baloot scenario. The third-project fixture, onboarding path and corresponding test are absent. |
| P5-04 | Unstated | NOT STARTED | No `docs/engine/ONBOARDING.md` or merged equivalent was found. |
| P5-05 | Unstated | NOT STARTED | `governor.py:26` still contains a project literal. P2-06 and the stated leak test and allowlist remain outstanding. |
| P5-06 | Unstated | NOT STARTED | `baloot.sh` and `sup/baloot/closure.json` remain the entry and manifest. No `merge.sh` / `sup/merge/` rename or compatibility-alias test was found. |
| FA-01 | Unstated | BLOCKED | No final acceptance report or issue closure receipt is available. Section G records the remaining source, runtime and owner criteria. |
| Delivery 1 | Merged / qualified | DONE | #47 (`c58b7d2`). `.github/workflows/pilot-qualification.yml:68` asserts exact checkout. `sup/ci/plan-delivery-evidence.json:11` retains successful selftest/E2E and review on `8415781`. |
| Delivery 2 | Merged / qualified | DONE | #48 (`a894fe0`). `sup/prep/snapshot.py:151` handles legacy retirement. `sup/tests/test_snapshot_legacy_lifetime.py:33` and `:40` cover leased and undecidable entries. `sup/ci/plan-delivery-evidence.json:26` binds the qualified head. |
| Delivery 3 | Merged / qualified | DONE | #49 (`15b1012`). `sup/owner_telegram.py:278` retains the public entry across extracted modules. `sup/tests/test_owner_telegram_extraction.py:10` and `:15` cover extraction and discovery. `sup/ci/plan-delivery-evidence.json:41` holds the receipt. |
| Delivery 4 | Merged / qualified | DONE | #50 (`6cc5491`). `sup/landing_parts/qualification.py:21` takes the trusted context. `sup/tests/test_landing_context.py:18` and `:48` cover propagation and source refusal. `sup/ci/plan-delivery-evidence.json:56` holds the receipt. |
| Delivery 5 | Merged / qualified | DONE | #51 (`ba202c6`). `sup/plan-next.py:87` routes to extracted mechanisms. `sup/tests/test_plan_next_extraction.py:11` covers preserved functions/signatures. `sup/ci/plan-delivery-evidence.json:71` holds the receipt. |
| Delivery 6 | Merged / qualified | DONE | #52 (`30edef3`). `sup/plan_evidence.py:68` imports extracted providers. `sup/tests/test_plan_evidence_extraction.py:40` and `:44` cover retained method bodies and injection. `sup/ci/plan-delivery-evidence.json:86` holds the receipt. |
| Delivery 7 | Merged / qualified | DONE | #53 (`32ab241`). `sup/agreement_producer.py:43` imports extracted domains. `sup/tests/test_agreement_extraction.py:10` covers preservation. `sup/ci/plan-delivery-evidence.json:101` holds the receipt. |
| Delivery 8 | Merged / qualified | DONE | #54 (`6fc5091`). `sup/isolate.py:35` imports extracted isolation domains. `sup/tests/test_isolation_extraction.py:15` and `:21` cover preserved launcher and discovery. `sup/ci/plan-delivery-evidence.json:116` holds the receipt. |
| Delivery 9 | Merged / qualified | DONE | #55 (`6d941a5`). `sup/health_invariants.py:49` loads the extracted domains. `sup/tests/test_health_extraction.py:14` covers the original functions. `sup/ci/plan-delivery-evidence.json:131` holds the receipt. |
| Delivery 10 | Merged / qualified | DONE | #56 (`78fc73a`). `sup/cmdlink/source.py:8` checks the assembled worker closure. `sup/tests/test_cmdlink_extraction.py:129` verifies the historical standalone bytes. `sup/ci/plan-delivery-evidence.json:146` holds the receipt. |
| Delivery 11 | Merged / qualified | DONE | #57 (`7cec81c`). `sup/tests/support/remaining/extraction.json:1` records extracted tests. `sup/tests/test_remaining_extraction.py:11` and `:17` cover byte preservation and discovery. `sup/ci/plan-delivery-evidence.json:161` holds the receipt. |
| Delivery 12 | Merged / qualified | DONE | #58 (`36d4e5f`). `sup/tests/e2e/run.py:146` retains the connected entry. `sup/tests/test_e2e_extraction.py:16` covers the complete sequence. `sup/ci/plan-delivery-evidence.json:176` holds the receipt. |
| Delivery 13 | Merged / qualified | DONE | #59 (`3bfd4f5`). `sup/checks/size_guard.py:94` enforces shipped-size policy. `sup/tests/test_s12_size.py:33` and `:114` cover shipped inventory and exact debt. `sup/ci/plan-delivery-evidence.json:191` holds the receipt. |
| Delivery 14 | Final receipt required | PARTIAL | #60 merged `e18da80` with the same tree as candidate `10235cc`. The committed ledger ends at delivery 13 (`sup/ci/plan-delivery-evidence.json:5`). The historical run for `e18da80` is on the merge SHA. The final candidate conversation receipt in `ROADMAP.md` remains UNVERIFIED offline. |
| G-01 | Unstated | PARTIAL | Phase 0 has 34 completed rows at the audited head. The repair12 tracker snapshot in the repair12 open-units tracker predates the later closures. The current #1 and unit closure receipt, merged links and the three residual dispositions remain. |
| G-02 | Unstated | BLOCKED | `sup/tests/e2e/expected-failures.json:1` is empty. The historical #47–#59 ledger records other heads. P1-01 through P1-03 and the landed-head test receipt remain. |
| G-03 | Unstated | UNVERIFIED | The source can wait for verified sync at `sup/landing.py:340` and has receipt coverage at `sup/tests/test_round6_sync_landing.py:148`. Live landing, 7 days of custody and first-pass reports, and the #1726 resolution were unavailable. |
| G-04 | Unstated | NOT STARTED | `governor.py:26` still has a product path. No core leak test or empty allowlist exists. |
| G-05 | Unstated | PARTIAL | #90. `sup/engine/pilot_profile.py:60` checks identity and `:80` still selects a default. `sup/tests/test_pilot_profile.py:101` covers v1 refusals. P2-02 and full schema/caller proof remain. |
| G-06 | Unstated | NOT STARTED | #404 tests individual declared revisions. `sup/checks/function_extraction.py:25` still compares runtime AST signatures. No unified registry or cross-version verification exists. |
| G-07 | Unstated | UNVERIFIED | The Aqar live tree, shadow decisions, pre-cutover logs and post-cutover merge window are outside the available checkout. The owner-approved criteria appear in shared plan §F. |
| G-08 | Unstated | PARTIAL | `sup/tests/test_baloot_current_wiring.py` and `sup/tests/test_plan_next_extraction.py:11` retain Baloot checks. No P4-07 Aqar parity or shared-engine results were available. |
| G-09 | Unstated | NOT STARTED | No generic installer, template, CI fixture or corresponding test is tracked. P5-01 through P5-03 remain. |
| G-10 | Unstated | PARTIAL | #523/#524 and `sup/ci/README.md:330` document the merge queue and required aggregator. The record differs from §F-1. Historical exact-head review/qualification evidence is retained in `sup/ci/plan-delivery-evidence.json:5`. No current readback or complete per-PR review/no-bypass inventory was available. |
| G-11 | Unstated | NOT STARTED | The required engine, profile, modules, onboarding and Aqar runbook files are absent. P2-21, P4-11 and P5-04 remain. |

Older merges outside the 300-PR snapshot were checked against Git history and
the retained delivery ledger. Items with unchanged status are included where
the evidence changed or the shared plan gained a status.

## Discrepancies

- The shared plan still showed #146, #94 and #148 in flight. #146 and #148
  merged, and #152 superseded #94. The original 70-PR estimate includes two
  unassigned slots closed under owner decision 29.
- The published Phase 0 audit predates #625 and #626. P0-23 is complete in
  source. P0-13 still needs 13b. #629, #630, #632 and #633 were open at the
  audit snapshot. #630, #632, #633 and #634 have since merged; #634 fixed
  decision-inventory fixtures for #629 and added no production slice. #629 is
  still open.
- P0-07's credit receipt is already separate. The prep re-gate still publishes
  to the original evidence path. P0-56's five recovered documentation topics
  match #157. P0-62's accepted scope was narrowed to plan selection in #462.
- The backlog re-audit contained duplicate candidates. B15-11 terminal-close
  replay is covered at `sup/tests/test_task_close_terminal.py:248` (#436).
  B15-22 head binding is covered at `sup/tests/test_plan_pr_binding.py:37`.
  B15-37 retains full output and bounds the preview in
  `sup/plan_remedy_parts/child_output.py:11`. The real-child check is at
  `sup/tests/support/remaining/remedy_agreement.py:191`.
  B15-74 durable publication landed in #585, with coverage at
  `sup/tests/test_plan_reminder_receipt_publication.py:50`.
- #60 merged the Delivery 14 source. The local snapshot lacks its final
  conversation receipt. The historical run on the merge SHA is a separate
  observation. #87 retired one of the 11 S12 exceptions recorded in
  `STRUCTURE.md`. The current exception inventory has 10.
- The shared plan's 300-line assumption predates owner decision 14 (#434)
  and its tooling gate (#442). Its F-1 ruleset differs from the merge queue
  documented by #524 and wired in #523. Current settings need live readback.
- The 11/22 repair12 issue count and the calendar dates are historical estimates
  or observations. The current critical path remains Phase 0. For Aqar shadow
  acceptance, F-11 ends the window after 7 days or 150 merges, whichever comes
  first, with the stated agreement checks.

## Pending owner decisions

- **Decision 71 (2026-12-01):** Per-project profile settings select merge authority (`merge_by=owner|pilot`) and the number of clean independent exact-head reviews (`required_reviews=0|1|2`); main defaults to pilot-2. All modes require green hosted qualification including `pilot-gate`, decision-14 size and format caps, no unresolved review threads, and merge-queue submission with `--match-head-commit`, never `--admin`. The pilot cannot change these settings. The new rule takes effect only after ENG-merge lands and the owner separately lands it on the live pilot; until then the supervisor keeps existing merge delegation and the pilot does not merge.

- **P0-35 and P0-38.** Decided (option A and option D). No open owner decision remains; the specs are in progress.
- **PR #484.** Confirm closure after the replacement P0-45r work meets the
  condition in owner decision 42. The supplied snapshot still lists the draft.
- **PR-G grants.** The owner disposition and grant issuance receipts remain
  pending. #617 proves trusted successor-grant validation. No issuance receipt
  attributable to PR-G was available in this audit.
- **P0-31 through P0-33 and issue #503.** Resolve the central identity mapping
  and lifecycle scope, and the held c3 transport follow-up under decision 49.
- **Later phases.** F-9 needs the Aqar network measurement. F-10 and F-12 need
  the overlap wait and first-pass target. Operational cutovers need owner go.

## Counts as of 2026-12-01

The audit snapshot is `8bb7380`. The supervisor then updated the three merged
PRs (#630 P0-25, #632 P0-29, #633 P0-40, merged through the merge queue on
2026-12-01; supervisor-supplied) and the two owner decisions of the same day
(P0-35 option A and P0-38 option D, both now PARTIAL with a spec in progress).
Phase 0 moved from the audit counts DONE 34, PARTIAL 16, BLOCKED 8, IN FLIGHT 4
to DONE 37, PARTIAL 18, BLOCKED 6, IN FLIGHT 1.

| Phase | DONE | PARTIAL | NOT STARTED | BLOCKED | SUPERSEDED | CLOSED-EMPTY | IN FLIGHT | UNVERIFIED | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 37 | 18 | 5 | 6 | 1 | 2 | 1 | 0 | 70 |
| 1 | 1 | 1 | 0 | 7 | 0 | 0 | 0 | 1 | 10 |
| 2 | 1 | 8 | 14 | 0 | 1 | 0 | 0 | 1 | 25 |
| 3 | 2 | 14 | 1 | 1 | 0 | 0 | 0 | 1 | 19 |
| 4 | 0 | 4 | 4 | 1 | 0 | 0 | 0 | 6 | 15 |
| 5 | 0 | 0 | 6 | 0 | 0 | 0 | 0 | 0 | 6 |
| FA-01 | 0 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 |
| **Whole plan** | **41** | **45** | **30** | **16** | **2** | **2** | **1** | **9** | **146** |

Each item carries equal weight. DONE = 1, PARTIAL = 0.5 and every other status
= 0. The active denominator excludes the two CLOSED-EMPTY slots. Phase 0 is
**67.6%** (46/68 active rows: 37 + 0.5 x 18) and the whole plan is **44.1%**
(63.5/144 active items, including FA-01: 41 + 0.5 x 45). Counting every listed
row gives **65.7%** (46/70) and **43.5%** (63.5/146), respectively. Nine items
in Phases 1 to 4 are UNVERIFIED and score zero. Section G criteria and the
historical 14-delivery sequence overlap the work counts and are tracked outside
the score.
