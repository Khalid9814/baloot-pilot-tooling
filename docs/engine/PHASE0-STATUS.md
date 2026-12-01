# Phase 0 status

- Audit date: 2026-12-01
- Base: `origin/main` `8bb7380`
- Evidence: [source, test and PR anchors](ROADMAP-CHANGES.md#item-changes)
- Later PR results and spec updates come from the 2026-12-01 supervisor update.

## Counts

| Status | Rows |
|---|---:|
| DONE | 37 |
| PARTIAL | 18 |
| NOT STARTED | 5 |
| BLOCKED | 6 |
| SUPERSEDED | 1 |
| CLOSED-EMPTY | 2 |
| IN FLIGHT | 1 |
| UNVERIFIED | 0 |
| Total | 70 |

Weighted completion is **67.6%** across 68 active units and **65.7%**
across all 70 rows. [Calculation](ROADMAP-CHANGES.md#counts-as-of-2026-12-01)

## Unit status

| ID | Status | Evidence / gap |
|---|---|---|
| P0-01 | BLOCKED | Unit-file map, tracker updates and A2-16 disposition need the tracker/source evidence. |
| P0-02 | DONE | #146. Exact review-source wiring revision. |
| P0-03 | DONE | #404. Generic declared revisions and fail-closed history checks. |
| P0-04 | BLOCKED | The owner confirmed the exact #1728 CI contract and Owner chain are unavailable. |
| P0-05 | BLOCKED | P0-04 must supply the source for full Completion replay and size-safe helper extraction. |
| P0-06 | DONE | #387/#395. Initial and repair body publication wait for the verified remote head. |
| P0-07 | PARTIAL | #83 separates the credit receipt. Prep still overwrites the original transcript on re-gate. |
| P0-08 | PARTIAL | #486/#541/#577 landed. Finish immutable transfer and replay. Draft #558 is open. |
| P0-09 | DONE | #488. Typed assembly refusals stay distinct from supervisor decisions. |
| P0-10 | BLOCKED | The second incident's frozen admission/body bytes are missing for replay and bound receipts. |
| P0-11 | DONE | #424. Publication fence uses one deadline across nested operations. |
| P0-12 | DONE | #460/#492/#500. Typed outcomes and delivery reconciliation. Follow-up issue #503 remains held. |
| P0-13 | PARTIAL | #626 merged 13a. Migrate 13b readers and test relevant-change invalidation through them. |
| P0-14 | PARTIAL | Wire the shared receipt into gate and migrate mergegate's legacy marker after P0-13. |
| P0-15 | DONE | #219. Typed disposition record binds incident, resolution, generation and next state. |
| P0-16 | DONE | #231. State check keeps unresolved or mismatched typed disposition custody held. |
| P0-17 | DONE | #391/#414. Acquire, validate, renew and release leased PR-state revisions. |
| P0-18 | IN FLIGHT | 18a merged as #440. #629 (18b) needs a production fix for state mutation on refusal in the cloud-review and repair consumer migration. |
| P0-19 | DONE | #152 superseded #94. Full sources are retained when projections are capped. |
| P0-20 | PARTIAL | #427/#429 landed the ledger groundwork. The owner approved continuing after a cloud-review timeout with an explicit incomplete-review receipt. Spec in progress. |
| P0-21 | NOT STARTED | Existing 12/6/8 KB caps need explicit receipts at the consumers after P0-20. |
| P0-22 | DONE | #86/#41. Grant validation and supersession use the authoritative allowance in alerts. |
| P0-23 | DONE | #479/#625. A scope release retries when the dependency is restored, under the same identity. |
| P0-24 | PARTIAL | #221. Bind the historical LR119 answer contract and prove restart and remedy replay. |
| P0-25 | DONE | #630 merged 2026-12-01 per merge queue (supervisor-supplied). Canonical owner answer forms are centralized. |
| P0-26 | PARTIAL | #38/#155. Restart and no-replay checks exist. Prove a persistent operator alert for uncertainty. |
| P0-27 | PARTIAL | #83 binds credit to repair evidence. Use one fresh incident identity at both entry and credit. |
| P0-28 | DONE | #406/#417/#443/#452. Scope-gap and opted-in asks use direct owner delivery. |
| P0-29 | DONE | #632 merged 2026-12-01 per merge queue (supervisor-supplied). Stalled-operation alerts build on the operation-phase records in #591. |
| P0-30 | PARTIAL | #163 revised the guide. Reconcile it with P0-23 through P0-26 and record offline fixture review. |
| P0-31 | BLOCKED | Config-entry SSH approach is approved. The central identity mapping and callsite are unresolved. |
| P0-32 | PARTIAL | #440 migrated claim-state reads. Verify remote claim against the approved central SSH identity. |
| P0-33 | BLOCKED | Central SSH mapping and authoritative lifecycle scope still need resolution. |
| P0-34 | DONE | #419/#431. Claim refresh uses state CAS and recovers interrupted writes. |
| P0-35 | PARTIAL | The owner approved option A, publishing the evidence pair as one generation with an atomic manifest pointer. Spec in progress. |
| P0-36 | DONE | #385/#546. Worker sync pins the central helper and state roots and preserves the local root. |
| P0-37 | DONE | #75. Worker runtime uses tool roots from the verified generation. |
| P0-38 | PARTIAL | #75/#80 supply groundwork. The owner approved option D, which makes the raw launcher optional, omits a layout marker and retains `_layout`. The spec is in progress and still needs a trusted source of `ExpectedSource`. |
| P0-39 | DONE | #518. Extracted state policy helpers preserve wrapper and package identity. |
| P0-40 | DONE | #633 merged 2026-12-01 per merge queue (supervisor-supplied). The PR covers two-host release revision and ownership. |
| P0-41 | DONE | #407. Frozen registry validates the required bindings for each producer kind. |
| P0-42 | PARTIAL | #407 provides the registry. Wire all producer types into the durable consumer after P0-08. |
| P0-43 | PARTIAL | #392/#450. Slice C must reject coupled single-file updates and validate the full bundle before install. |
| P0-44 | DONE | #472. Decision bytes carry verified owner chain evidence and a matching receipt. |
| P0-45 | PARTIAL | #620 merged PR4a-1. PR4a-2 must propagate `--state`. PR3b-2 and remaining rollout/cutover remain. |
| P0-46 | PARTIAL | Worker state is observed. Typed host/marker freshness and durable install deferral remain. |
| P0-47 | DONE | #218. Generation identity and wire inventory are derived from a single immutable capture. |
| P0-48 | PARTIAL | #482/#530/#617. Wire worker pack/install and bind its receipt under the reviewed successor grant. |
| P0-49 | PARTIAL | #220/#364. State-generation consumer still needs the verified inventory and failure/partial coverage. |
| P0-50 | DONE | #199. Journaled state generation install fsyncs and recovers an interrupted publication. |
| P0-51 | DONE | #445/#448. Interrupted lesson publication recovers and generated readers check the journal. |
| P0-52 | NOT STARTED | Serial command budgets, the heartbeat/release reserve and replay coverage remain. |
| P0-53 | DONE | #201. Durable per-request sync failure history survives until verified recovery. |
| P0-54 | NOT STARTED | Define and enforce one installed protocol identity across cmdlink update and state-only sync. |
| P0-55 | DONE | #134/#150. Watchdog detector 11 reports missing, stale or invalid host capacity. |
| P0-56 | DONE | #157. All five b4-extra documentation topics are covered in the landing guides. |
| P0-57 | SUPERSEDED | The Task close package replaced the planned rename of `sup/task-publish.py`. |
| P0-58 | DONE | #393/#408. Task GO binds issue and finish transitions to authenticated custody. |
| P0-59 | DONE | #436. Terminal Task close reconciles exact provider events and retains custody on uncertainty. |
| P0-60 | NOT STARTED | Prep still needs terminal Task-close wiring and entry-path coverage. |
| P0-61 | DONE | #459/#465/#470/#476. Merge-slot terminal close runs before slot accounting. |
| P0-62 | DONE | #462. Plan-selection reconciliation fulfills the narrowed scope. Claim/cloud hooks were dropped. |
| P0-63 | NOT STARTED | Add a Suknana Task-close refusal before side effects and exercise the real entry point. |
| P0-64 | DONE | #148. Host-capacity, central-host checks and locked-guard follow-ups landed. |
| P0-65 | DONE | #467. An authenticated clarification request can follow an unclear answer. |
| P0-66 | DONE | #458. Continuation release requires the literal approval token. |
| P0-67 | DONE | #455. CLOSED merge-slot marker pruning has regression coverage. |
| P0-68 | DONE | #496. Telegram poll work is isolated by PR. #497 is a separate named-test gate. |
| P0-69 | CLOSED-EMPTY | Owner decision 29 closed the unassigned follow-up slot. |
| P0-70 | CLOSED-EMPTY | Owner decision 29 closed the unassigned follow-up slot. |

## Ordered remaining work

1. **P0-18b** — #629 is the only in-flight Phase 0 item and needs a
   production fix round. Its decision-inventory fixture prerequisite #634
   merged 2026-12-01 per merge queue (supervisor-supplied).
2. **P0-13b → P0-14** — Migrate the receipt readers after the prep lane
   clears, then migrate mergegate's marker authority.
3. **P0-20b2 → P0-21** — Finish the spec for the approved incomplete-review
   receipt, wire the live ledger and timeout receipt, then record consumer byte caps.
4. **P0-43 slice C → P0-48c → P0-52 → P0-54** — Resolve the install-path
   gaps, wire the worker release, then implement budgets and protocol identity.
5. **P0-07 → P0-08 → P0-42** — Retain the original evidence pair, complete
   transfer, then wire all producer types. P0-27 also follows P0-07.
6. **P0-45** — Finish PR4a-2 and PR4b before PR3b-2, then verify cutover.
7. **Other follow-ups** — P0-24 and P0-26 precede P0-30. P0-32 follows
   P0-18 and the identity mapping. P0-35 and P0-38 are in spec, including
   the trusted `ExpectedSource` design for P0-38. P0-46, P0-49, P0-60 and P0-63 remain.

## Blocked

- P0-01: unit-file map and current tracker/A2-16 evidence.
- P0-04 → P0-05: exact historical #1728 CI and Owner-chain source.
- P0-10: exact second-incident frozen admission/body bytes.
- P0-12c3: follow-on to P0-12, held as issue #503 under
  decision 49. The owner must lift the hold and authorize a plan.
- P0-31: owner central SSH identity/host mapping and callsite decision.
- P0-33: owner mapping and queue/spec scope resolution.
