# Phase 0 status

- Audit date: 2026-12-01
- Base: `origin/main` `df8d311` (status is as of this commit)
- Source: independent audit and independent verification report
- Governance edits: none

## Counts

| Status | Rows |
|---|---:|
| DONE | 32 |
| PARTIAL | 24 |
| NOT STARTED | 5 |
| NEEDS RE-AUDIT | 1 |
| BLOCKED | 5 |
| SUPERSEDED | 1 |
| CLOSED-EMPTY | 2 |
| Total | 70 |

The verification report counted NOT STARTED 6, including P0-07. Its factual
correction moves P0-07 to NEEDS RE-AUDIT; the verified DONE/PARTIAL/BLOCKED
and SUPERSEDED counts are unchanged. CLOSED-EMPTY rows are excluded from
the 68 active-unit denominator.

## Unit status

| ID | Status | Evidence / gap |
|---|---|---|
| P0-01 | BLOCKED | Unit-file map absent; tracker evidence and A2-16 residual need resolution. |
| P0-02 | DONE | Merged #146; pre-repair12 commit 0a6e691. |
| P0-03 | DONE | Merged #404; pre-repair12 commit ed69264. |
| P0-04 | PARTIAL | Exact #1728 CI and Owner-chain evidence not imported. |
| P0-05 | PARTIAL | Completion journey binding and helper extraction remain; depends on P0-04. |
| P0-06 | DONE | Merged #387 and #395. |
| P0-07 | NEEDS RE-AUDIT | `sup/env-credit.sh` is 830 bytes; re-gate records exist; transcript unverified. |
| P0-08 | PARTIAL | Producer/consumer coverage and remaining A-D chain are incomplete; see audit. |
| P0-09 | DONE | Merged #488. |
| P0-10 | BLOCKED | Second incident frozen admission/body bytes unavailable. |
| P0-11 | DONE | Merged #424. |
| P0-12 | DONE | Parent acceptance complete; c3 transport remains blocked at #503. |
| P0-13 | PARTIAL | 13b reader migrations and relevant-change invalidation tests remain. |
| P0-14 | PARTIAL | Accepted mergegate marker-authority migration remains. |
| P0-15 | DONE | Pre-repair12 refs #213/#219; see audit. |
| P0-16 | DONE | Pre-repair12 refs #228/#231; see audit. |
| P0-17 | DONE | Pre-repair12 refs #388/#391 and #410/#414; see audit. |
| P0-18 | PARTIAL | 18b cloud-review and repair-lifecycle consumer migration remains. |
| P0-19 | DONE | Pre-repair12 refs #151/#152; see audit. |
| P0-20 | PARTIAL | 20b2 live ledger wiring and completion refusal remain. |
| P0-21 | NOT STARTED | No merged slice found; the exact acceptance text still has to be recovered (see audit). |
| P0-22 | DONE | Pre-repair12 refs #86/#41; see audit. |
| P0-23 | PARTIAL | Dependency-unavailable/restored regression through source_generation is missing. |
| P0-24 | PARTIAL | Historical LR119 answer contract and restart/remedy replay are missing. |
| P0-25 | PARTIAL | Canonical answer registry and full end-to-end coverage remain. |
| P0-26 | PARTIAL | Specified regression matrix and persistent uncertain-delivery alert are unverified. |
| P0-27 | PARTIAL | Unified incident identity/freshness across entry pin and credit is absent. |
| P0-28 | DONE | Merged #406. |
| P0-29 | PARTIAL | Stalled-operation alert integration remains; #591 covers phase records. |
| P0-30 | PARTIAL | Offline fixture review receipt is unverified. |
| P0-31 | BLOCKED | Owner-provided central SSH identity/host mapping and callsite decision needed. |
| P0-32 | PARTIAL | Central SSH identity acceptance is not evidenced. |
| P0-33 | BLOCKED | Owner mapping and authoritative queue/spec scope resolution needed. |
| P0-34 | DONE | Merged #431. |
| P0-35 | PARTIAL | Paired evidence publication/CAS and race/failure tests remain. |
| P0-36 | DONE | Merged #385. |
| P0-37 | DONE | Pre-repair12 commits ac80414 and bf845e6; see audit. |
| P0-38 | PARTIAL | R3 source-text rewriting remains. |
| P0-39 | DONE | Merged #518. |
| P0-40 | PARTIAL | Integrated two-host release-revision/ownership acceptance is unproven. |
| P0-41 | DONE | Merged #407. |
| P0-42 | PARTIAL | Consumer and durable-publication contract is missing. |
| P0-43 | PARTIAL | Slice C single-file bypass and full-bundle install validation remain. |
| P0-44 | DONE | Merged #472. |
| P0-45 | PARTIAL | PR3b-2 and PR4 rollout/cutover clauses remain. |
| P0-46 | PARTIAL | Typed freshness/deferral contract remains. |
| P0-47 | DONE | Merged #218. |
| P0-48 | PARTIAL | 48c worker pack/install consumer and receipt binding remain. |
| P0-49 | PARTIAL | state_generation.py consumer remains unwired. |
| P0-50 | DONE | Merged #199. |
| P0-51 | DONE | Merged #445 and #448. |
| P0-52 | NOT STARTED | A4-17 budget and replay clauses are not implemented. |
| P0-53 | DONE | Merged #201. |
| P0-54 | NOT STARTED | No implementation evidence for installed protocol identity contract. |
| P0-55 | DONE | Merged #134 and #150. |
| P0-56 | BLOCKED | Original four acceptance texts are incomplete; recover from owner/source. |
| P0-57 | SUPERSEDED | Obsolete predecessor; task_close module layout supersedes literal rename. |
| P0-58 | DONE | Merged #408. |
| P0-59 | DONE | Merged #436. |
| P0-60 | NOT STARTED | Task close is wired in active-slot, not prep. |
| P0-61 | DONE | Merged #459, #465, #470, #476; #462 covers P0-62. |
| P0-62 | DONE | Merged #462. |
| P0-63 | NOT STARTED | Suknana Task-close refusal guard is absent. |
| P0-64 | DONE | Merged #148. |
| P0-65 | DONE | Merged #467. |
| P0-66 | DONE | Merged #458. |
| P0-67 | DONE | Merged #455. |
| P0-68 | DONE | Merged #496; #497 fixes the P0-68 test-table parser. |
| P0-69 | CLOSED-EMPTY | Owner decision 29; no active acceptance. |
| P0-70 | CLOSED-EMPTY | Owner decision 29; no active acceptance. |

## Next fileable items

Order adjusted from the verification report: items gated on the P0-07 re-audit (P0-08, P0-27) are moved last.

1. **P0-23** — Add dependency-unavailable/restored regression through the real
   poll/recovery path.
2. **P0-04** — Import exact #1728 CI/Owner-chain evidence; unlocks P0-05.
3. **P0-13** — Implement shared receipt API (13a) and reader policy.
4. **P0-18** — Land 18b cloud-review and repair-lifecycle consumers.
5. **P0-20** — Complete 20b2 live ledger wiring and completion refusal.
6. **P0-43 slice C** — Cover coupled single-file updates and full-bundle install.
7. **P0-48c** — Add worker pack-release/install-release consumer and receipt.
8. **P0-08** — Resume producer/consumer split after P0-07 re-audit.
9. **P0-27** — Bind entry pin and environment credit after P0-07 re-audit.

## Blocked

- P0-01: unit-file map and current tracker/A2-16 evidence.
- P0-10: exact second-incident frozen admission/body bytes.
- P0-12c3 (follow-on of the DONE row P0-12, not a BLOCKED row): #503 held under
  decision 49; owner must lift hold and authorize plan.
- P0-31: owner central SSH identity/host mapping and callsite decision.
- P0-33: owner mapping and queue/spec scope resolution.
- P0-56: original four acceptance texts.

Eight DONE rows rely on pre-repair12 commits: P0-02 (#146), P0-03 (#404),
P0-15 (#213/#219), P0-16 (#228/#231), P0-17 (#388/#391, #410/#414),
P0-19 (#151/#152), P0-22 (#86/#41 refs), and P0-37 (ac80414, bf845e6).
These references are listed in the independent verification report; see the
full audit for source paths and acceptance details.
