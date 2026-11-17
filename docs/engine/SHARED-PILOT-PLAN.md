# Shared pilot plan v2: one engine for Baloot, Aqar and future projects

v1 was approved by the owner on 2026-11-16 («اعتمد توصياتك الست وابدأ التنفيذ»); its six decisions below still hold.
v2 (2026-11-17) answers the owner's request to make the plan complete rather than approximate: the supervisor and Luna each studied the Baloot pilot, the Aqar pilot, `baloot-platform` and `Aqar`, wrote independent plans, then reconciled them (section H). v2 is a proposal until the owner approves it; its new owner questions are in section F.

## Owner decisions (2026-11-16)

1. The companion landing guard (`sknana-tools/cmdlink.sh`) is owned by the Suknana
   supervisor and fixed in Phase 0, starting from the Baloot supervisor's
   reference work.
2. Isolation is an engine default: the agent sandbox has no network and agent code
   never runs on the host outside the isolation wrapper. Measuring Aqar's network
   need is a plan item (a new tool).
3. `gh pr merge --admin` is not ported; branch protection stays.
4. P2 rule (the 2026-11-13 order): a non-blocking P2 is recorded as a follow-up and
   the PR merges. Blocking: P0, P1, or a P2 that is security-related or dangerous
   (fail-open in a gate, verifier, monitoring or authority path; hidden information;
   data loss; stale-action acceptance) or of uncertain impact.
5. Two independent reviews on the same exact head: Codex and an independent Claude reviewer.
6. Baloot resumes on its current engine after repair12, audit13 and polish;
   generalisation runs on main in parallel without changing behaviour.

2026-11-17. Base: `baloot-pilot-tooling` `13731d0`, `aqar-autopilot` `f026f1c`, `baloot-platform` `ce4e06c`, `Aqar` `6f03f69`. **[A]** = assumption; **[V]** = re-verified today.

Legend used in the tables:
- **Seal:** P = prep closure (`sup/prep/closure.json`, 46 members, plus behaviour revisions and wiring parts); B = baloot closure (`sup/baloot/closure.json`, 27 members); D = needs a declared revision in `sup/checks/baloot_wiring_revision.py` (see P0-03); F = function or method extraction certificate (`extraction.json`, behaviour ledgers); C = cmdlink payload, which changes generated companion bytes (`companion/manifest.json`, exact exception, #129 guard); – = not sealed.
- **CI:** L = local `local-qual.sh` on khalidWorks (tests/docs-only PRs, owner decision); H = one hosted `pilot-qualification` run (35-40 min, billed).
- **Who:** Pi = tooling pilot (sandboxed, no network, self-contained issue); BS = Baloot supervisor (khalidWorks access); SS = Suknana supervisor; AS = Aqar supervisor (live Aqar host); O = owner.

PR size rule used in this plan: **each PR is under 300 changed hand-written lines**. Verbatim history copies, regenerated seal output and pure renames are excluded but listed in the PR body (owner question F-6). The tooling pilot's `MAX_DIFF=800` currently counts them (#146: 263 counted, 162 hand-written).

---

## A. Target architecture

### A1. Three layers with exact boundaries

| Layer | Location | What it may contain | What it may not contain |
|---|---|---|---|
| **Core** | Entry scripts (`prep.sh`, `baloot.sh`→`merge.sh` in P5-06), `gate.sh` runner, `gate-summary.sh`, `mergegate.sh`, `premerge.sh` driver, watchdog, `governor.py`, `heavy.sh`, `sup/prep/*`, `sup/baloot/*` (→`sup/merge/*`), landing/generations/`run-landed.py`, `sup/test-isolated.sh`, `sup/checks/*`, owner outbox/channel, `sup/engine/*`, claims, label machine, queue format, receipt grammar, sealed registry | Mechanisms, profile reads, hook calls, generic `resolve_*` library | Any project literal (`baloot`, `aqar`, `/home/khalid`, `Khalid9814`, `KhalidWorks`, hosts, IPs, models, labels, issue numbers, check names); leak test P5-05 |
| **Profile** | `profiles/<name>/profile.env` (scalars, existing grammar of `sup/engine/pilot_profile.py`) plus `profiles/<name>/policy.json` (lists, globs, regexes, tables), validated by a stdlib-only schema in `sup/engine/profile_schema.py` | Data only, never executed; identity keys have no default | Secret values (paths to secrets are allowed); code |
| **Project module** | `projects/<name>/` with `module.json` (manifest: hooks, owned paths, sealed records), `hooks/` (Python or shell entry points), `prompts/`, `lessons/`, `sealed/`, `tests/` | Product knowledge: gate discovery, regeneration order, resolver rules, task sources, admission, review-rule items, domain verifiers | Reusable mechanisms; direct GitHub writes (only via core `sup/ghwrap.sh`) |

Hook contract (core calls, module implements; each returns JSON on stdout, exit 0/1/2 = pass/fail/infra; a missing hook fails closed unless `module.json` declares it `absent-ok`):

`gate_plan(changed, base)`, `gate_run(step)`, `regen()` (ordered, fail-closed), `resolve_conflict(path)`, `verify_domain()`, `start_admission(task)`, `next_tasks()`, `successor(pr)`, `review_rules()` (prompt items), `overlap_classify(paths)`, `size_policy(diff)`, `packet_check(packet)`, `prereqs(worktree)` (build/generate/db prerequisites), `parity_inputs()`.

### A2. Profile keys (merged from both products)

E = exists today; all others are new.

1. **Identity (no default):** `PILOT_PROFILE_NAME` (E), `PILOT_PRODUCT_REPO` (E), `PILOT_BASE_BRANCH`, `PILOT_PRODUCT_DIR` (E), `PILOT_HOME` (E; code root, Aqar `AQAR_CODE_DIR`), `PILOT_DATA_DIR` (Aqar `AQAR_DATA_DIR`), `PILOT_STATE_DIR` (E), `PILOT_RUNS_DIR`, `PILOT_LOG_FILE` (E), `PILOT_CACHE_DIR`, `PILOT_BACKUP_DIR`, `PILOT_TOOLS_ROOT` (`/home/khalid/work/codex-tasks`), `PILOT_CENTRAL_HOST` (replaces `BALOOT_HOST:-khalidWorks`), `PILOT_WORKER_HOSTS`, `PILOT_CENTRAL_SSH_TARGET`, `PILOT_CENTRAL_SSH_PORT`, `PILOT_CENTRAL_SSH_KEY_PATH`, `PILOT_UNIT_PREFIX`, `PILOT_BRANCH_PREFIX`, `PILOT_GH_ACCOUNT`, `PILOT_MODULE`.
2. **Slots and load:** `PILOT_WRITER_SLOTS` (per host), `PILOT_QUEUE_SLOT`, `PILOT_GOVERNOR_LEVELS` (green/yellow/red to slots and test workers), `PILOT_GOVERNOR_THRESHOLDS` (PSI, load per core), `PILOT_GOVERNOR_HYSTERESIS` (confirm 3 min, hold 10 min), `PILOT_HEAVY_SLOTS`, `PILOT_HEAVY_GREEN_EXTRA`, `PILOT_HEAVY_PRIORITY_SLOT`, `PILOT_HEAVY_MAX_WAIT_S` (5400), `PILOT_GATE_TIMEOUT_S` (2400), `PILOT_AGENT_MAX_JOBS` (6), `PILOT_ACTIVE_CAP` (10), `PILOT_GOAL`, `PILOT_MAX_FIX_ROUNDS` (Baloot 100), `PILOT_NOCHANGE_ESCALATE` (2), `PILOT_SELF_TRIAGE_ROUND` (3), `PILOT_RULES_MODE_SLOTS`.
3. **GitHub flow:** `PILOT_LABEL_PREFIX`, `PILOT_LABELS`, `PILOT_PAUSE_LABEL`, `PILOT_TRACKER_ISSUES` (roadmap, directives, ledger, deploy), `PILOT_RULESET_ID` (fallback only), `PILOT_REQUIRED_CHECKS_SOURCE` (`ruleset` or `policy`), `PILOT_REQUIRED_CHECKS`, `PILOT_MUST_PASS` (skipped is never success), `PILOT_CONDITIONAL_CHECKS`, `PILOT_NIGHTLY_GATE_WORKFLOW`, `PILOT_NIGHTLY_MAX_AGE_H` (30), `PILOT_DRAFT_POLICY`, `PILOT_MERGE_METHOD` (squash), `PILOT_MERGE_TRANSPORT` (`rest-put-sha` or `gh-match-head`), `PILOT_MERGE_APPROVAL_SWITCH` (Aqar `MERGE_APPROVED`), `PILOT_SIGNED_COMMITS`, `PILOT_COMMIT_TRAILERS`, `PILOT_PR_TITLE_REGEX`, `PILOT_PR_TEMPLATE`, `PILOT_PR_SIZE` (target/warn/hard), `PILOT_SIZE_EXEMPT_FILE`, `PILOT_CARRY_FORWARD` (Baloot disjoint base-sync), `PILOT_POSTMERGE_REFRESH`. There is no admin key: the merge code refuses `--admin` unconditionally.
4. **Reviews:** `PILOT_BOT_LOGIN`, `PILOT_BOT_TIMINGS` (8/10/15 min), `PILOT_REVIEW_MARKER` (for example `AQAR-AUTOREVIEW`), `PILOT_REVIEWER_AUTHOR_ID`, `PILOT_REVIEW_TRANSPORT` (`cloud` or `local-cli`), `PILOT_REVIEW_POOL_FILE`, `PILOT_THREAD_POLICY` (resolution required; accepted P2 stays unresolved), `PILOT_P2_POLICY` (owner order 2026-11-13).
5. **Models and isolation:** `PILOT_WRITER_MODEL`, `PILOT_REVIEW_MODEL`, `PILOT_SENSITIVE_WRITER_MODEL`, `PILOT_ROUTE_SENSITIVE_RE`, `PILOT_AGENT_SANDBOX` (workspace-write in bwrap), `PILOT_AGENT_NETWORK` (`none` default, `allowlist`), `PILOT_AGENT_NETWORK_ALLOW`.
6. **Path policy:** `PILOT_INSTRUCTION_FILES`, `PILOT_OWNER_RESERVED_GLOBS`, `PILOT_HOLD_GLOBS` (control plane to `hold`), `PILOT_IMMUTABLE_GLOBS` (`docs/audits/**`), `PILOT_HIGH_RISK_GLOBS`, `PILOT_NEVER_TRACK` (`.autopilot/`, `graphify-out/`), `PILOT_WORKSPACE_DIR` (`.autopilot`), `PILOT_GENERATED_GLOBS`, `PILOT_DOCS_ONLY_RULE`, `PILOT_EVIDENCE_PATH`, `PILOT_EVIDENCE_TEMPLATE`, `PILOT_PACKET_FIELDS`, `PILOT_LIBRARY_ADMISSION`.
7. **Gate environment:** `PILOT_NODE_VERSION`, `PILOT_PG_PORTS` (Aqar 5433 and 56400-56499), `PILOT_PG_FORBIDDEN_PORTS`, `PILOT_FORBIDDEN_DIRS`, `PILOT_NM_CACHE_KEYS`, `PILOT_MAIN_BASELINE_INTERVAL_H` (3).
8. **Owner channel:** `PILOT_OWNER_CHANNEL` (E), `PILOT_TELEGRAM_ENV_PATH`, `PILOT_NOTIFY_PREFIX`, `PILOT_ESCALATION_SID_PATH` (a path, never the SID), `PILOT_ESCALATION_FALLBACK` (5/15/10 min), `PILOT_OWNER_ANSWER_CHAIN`, `PILOT_STOP_FILES`, `PILOT_OWNER_DECISIONS_SOURCE`.

### A3. Modules

**`projects/baloot/`:**
- Gate discovery: `companion/devtools/gate.py` (lint, file-size, import boundaries, `typecheck:specs`, contract index, workflow `run:` steps, affected node/vitest/dart tests), `gate_pinned_on_base`, TAP compare, main baseline.
- Prerequisites: rule-engine and game-protocol builds, Prisma generate with a dummy URL, `nm-cache.sh`, `companion/localci/*` PG16 lanes.
- Governance: `sup/agreement_producer.py`, `sup/packet_agreement.py`, `sup/agreement_debate.py`, `sup/plan_owner.py`, `sup/ledger-approval-check.sh`.
- Review rules: server authority, hidden information, `stateVersion`, `rules_version`, timers, taqyeed (`autoreview/cloud/system.md` item 6, edge-case prompt in `gate.sh`).
- Trust pins: BALOOT v3.12 (read-only check; never modified).
- `companion/conductor/*` (#1527 publisher, backlog).
- Suknana worker link: `companion/sknana-tools/cmdlink.sh`, `sup/cmdlink-worker.sh`, `ap3-*` handlers, Windows paths.
- Prompts and `rules/standing-lessons.md` (808 lines).

**`projects/aqar/`:**
- Gate: the 15-step list of `gate.sh`, Admin Web isolation, a DB reset from the branch's own migrations, and CI env copied from `ci.yml`.
- Regeneration: the `premerge.sh:60-160` order and `GENERATED_RE`, with resolver rules (`resolve_counts`, `resolve_json3`, `resolve_yaml_union`, `resolve_md_regions`).
- Overlap regexes.
- Task sources: `RESUME_PLAN.md`, `LAUNCH_PLAN`, `PLAN-REMAINING-*.json`, `sup/series-check.sh`.
- `start_admission`: A1 cap 4, the compatibility matrix fetch at `prep.sh:794`, ARCH-FIRST.
- Size policy: `pr-size.py` 400/600/2000, `removed-tests.py`, `proven-kept.py`.
- `verify_domain`: 19 validators through `run_ci_full_validators.py`, plus reciprocal closure.
- Prompts: `rules-v2`, `rules-v2.1` `writer-core.md`, `references/`, `owner-decisions.md`, and the inline prompts of `prep.sh`/`aqar.sh`/`gate*.sh`.
- Aqar lessons.

### A4. Install path for a new project (Phase 5 target)

1. `sup/engine/install.py new <name>` copies `projects/_template/` (fail-closed hooks) and an empty `profiles/<name>/`.
2. Fill the identity keys; `install.py doctor <name>` checks schema, host = `PILOT_CENTRAL_HOST`, repo, labels, ruleset and required checks, state dirs, ports, absence of secrets.
3. Implement hooks until `install.py doctor --hooks` passes the template conformance tests.
4. `install.py seal --init <name>` creates the module's sealed records (closure of hook files, prompt digests); this needs owner approval because it is the initial trust root.
5. `install.py render <name>` renders systemd units from `sup/engine/units/*.in`. This is the same renderer that reproduces Baloot's `units/` byte for byte (P2-13).
6. Landing through `sup/land.sh --profile <name> --bootstrap` (generation, `--check-live`).
7. Shadow mode (`PILOT_MODE=shadow`, all GitHub writes denied in `sup/ghwrap.sh`) for at least 3 days, then the owner enables one writer slot.

### A5. Sealed records, generalised

- **Registry.** `sup/checks/sealed-registry.json` lists each record's kind, layer, verifier, regeneration command and Python version; `seal.py verify-all` and `seal.py regen <record>` operate on it. A test recomputes every hash, so hand edits fail.
- **Declared revisions.** A generic list (P0-03: path, before/after SHA-256, history copy, reason, issue) replaces the three fixed deltas, so a member change needs data plus review, not a verifier PR.
- **Placement.** Module records live under `projects/<name>/sealed/`. Each project's entry closure covers core entry files plus its hook files. Profiles are not sealed, but the landing records their digest in the generation manifest, and `run-landed.py` refuses a profile whose digest differs.
- **Signature normalisation.** Signatures are normalised to the 3.12 `ast.dump` form, so verifiers pass on both 3.12 and 3.13 (P2-08).

### A6. The tooling pilot (the agent writer)

- **What it is.** The pilot is a writer-only instance of the engine: profile `baloot-pilot-tooling` (renamed `pilot-engine` in P5), module `projects/engine-self/` (the allowed-files gate, diff checks and size guard of `sup/engine/tooling-pilot.sh`), and **no merge slot**. Supervisors merge after two exact-head reviews and the CI tier.
- **How it runs.** On Suknana, from a pinned landed generation (never main HEAD), with no network and self-contained issues.
- **Limits.** No `.github/`, `runtime-entry-inventory.json`, or sealed-verifier logic unless the issue is supervisor-written with exact hashes. P2-19 aligns its size count with the 300-line rule.

---

## B. Requirements matrix

Layer: C = core, Pr = profile, M = module. Status against `13731d0`: **E** exists, **Pa** partial, **Mi** missing.

| ID | Requirement (source) | Layer | Status | Delivered by |
|---|---|---|---|---|
| BP-01 | Governance files from the base SHA each cycle; fail closed if missing | C + Pr `INSTRUCTION_FILES` | Pa (Baloot hard-coded) | P2-15 |
| BP-02 | Packet completeness gate (TASK_WORKFLOW fields, README_IMPACT) | C + Pr `PACKET_FIELDS` | Pa | P2-10 |
| BP-03 | Changed ∪ staged ∪ untracked ⊆ EXPECTED_FILES at every step; growth only via bound grant | C | E | keep (parity P2-01) |
| BP-04 | Owner-reserved and high-risk matcher as data, `.github/` item approval | C + Pr | Pa | P2-16 |
| BP-05 | LOCAL=REMOTE=PR head; SHA-bound squash; no `--admin`; signed commits | C + Pr | E (REST PUT with `sha`, `active-slot.sh:306`) | P2-17 |
| BP-06 | Required checks from live ruleset; draft `skipped` never evidence; Ready only at slot | C + Pr | Pa | P3-01, P3-03 |
| BP-07 | Two reviews on the same head, per-part authorship, accepted-P2 record | C + M | E | keep |
| BP-08 | Repair loop ≤100; round = head change; 2 no-change rounds escalate | C + Pr | E | P2-02 (keys) |
| BP-09 | Commit trailers; no history rewrite | C + Pr | E | P2-15 |
| BP-10 | LIBRARY_ADMISSION two-phase, Context7 receipts | C + Pr | E | P2-10 |
| BP-11 | Gate parity: discovery, prerequisites, main-baseline PRE-EXISTING, TAP compare | M (baloot) | E (not modular) | P2-10 |
| BP-12 | Generators in order, never hand-edited, `.autopilot/` untracked | C + M | E | P2-10 |
| BP-13 | Game-rule review items unchanged; rule ambiguity goes to the owner | M | E | P2-10 |
| BP-14 | Never modify v3.12 pins or `PRE_LAUNCH_MODE.md` | Pr `IMMUTABLE_GLOBS` | Pa | P2-16 |
| BP-15 | Identity explicit, no defaults (repo, #1527, ruleset, labels, unit prefix, central host) | Pr | Pa (6 keys) | P2-02..P2-06 |
| BP-16 | CI cost guards: draft during fixes, one hosted run per final head | C | Pa | P3-01 |
| BE-01 | Sealed records stay byte-identical or change through their verifiers | C | E | P0-03, P2-07 |
| BE-02 | Landing generations, `--check-live`, verified `ap3-sync` | C (+M sync) | E | P1-07 |
| BE-03 | Central identity on SSH paths | C | Pa (#119, #143) | P0-31..33 |
| BE-04 | Isolation inputs derived from the real account | C | E (#115) | – |
| BE-05 | Companion landing guard | C | E (#129) | – |
| BE-06 | `.gitignore` from the landing runtime sets (#113 option B) | C | Mi | P2-12 |
| BE-07 | Python 3.12/3.13 signature stability | C | Mi | P2-08 |
| BE-08 | Size ratchet with `TRUSTED_PR_BASE`; near-cap files extracted first | C | E | P0-39 and per task |
| BE-09 | Owner channel durable outbox, chain-verified grants | C (+M plan_owner) | E | P2-18 |
| BE-10 | repair12 complete, audit13 clean, E2E 26/26 | C | Pa (11/22) | Phase 0-1 |
| BE-11 | Tooling pilot gates (allowed files, no hooks/config, size) | C | E (#127, #144) | P2-19 |
| BE-12 | Branch protection on the engine repo | ops | Mi | F-1 |
| AP-01 | ≥25-30 serial merges/day with pipelined CI/review and fast post-merge refresh | C + Pr | Pa | P3-01, P3-02, P3-12, P3-09 |
| AP-02 | Serial exact-SHA merge: checks + bot clean + independent PASS on one SHA; nightly scan green | C + Pr | Pa | P3-03 |
| AP-03 | Profile values (§2 of the Aqar product study) | Pr | Mi | P4-04 |
| AP-04 | Hooks: regen, resolve_conflict, gate, verify_domain, start_admission, next_tasks/successor | M | Mi | P2-09, P4-05 |
| AP-05 | Local gate mirrors `ci.yml`; CI-only failures detected | M + C | Pa (Baloot `ci-feedback` unit) | P3-07, P4-05 |
| AP-06 | Heavy lock, governor, node_modules cache by version and lockfile, cached tsc, disposable PG per run | C + M | Pa | P3-09, P3-11, P4-08 |
| AP-07 | Safety invariants (verified `prepared`, fail-closed, immutable `docs/audits`, no weakened tests or secrets) | C + Pr | Pa | P2-16, P4-06 |
| AP-08 | Owner decisions from #1440; `hold` for control plane; deploy never touched | Pr | Mi | P4-04 |
| AP-09 | Cutover adopts PRs, labels and queue; old and new never run together | C | Mi | P4-11 |
| AP-C1 | Instruction files, preflight, evidence template, PR template/title | Pr | Mi | P4-04 |
| AP-C2 | `autopilot:pause` issue stops every slot | C + Pr | Mi | P4-06 |
| AP-C3 | Caps: active 10, A1 4, Codex 6, writer slots | Pr + M | Pa | P4-04, P4-05 |
| AP-C4 | DB port ranges, forbidden dirs | Pr + C | Mi | P4-08 |
| AE-01 | D0001-D0026 invariants hold | C | Pa | P3, P4-07 |
| AE-02 | Draft-first CI with `ready-at`, `release_draft`, `undraft-pending` (D0017) | C | Pa | P3-01 |
| AE-03 | Self-gate pass reuse key (D0009, D0016); identity captured before = after (D0005-6) | C | Mi | P3-02 |
| AE-04 | `merge_gate` order, author-bound latest marker | C + Pr | Pa | P3-03 |
| AE-05 | Merge-error recovery via PR-commit association; durable post-merge queue (D0018) | C | Pa (`merge-journal.sh`) | P3-12 |
| AE-06 | Escalation files, push to session, Telegram fallback | C + Pr | Mi | P3-04 |
| AE-07 | Writer gate summary ≤200 lines, PASS/FAIL/INFRA | C | Pa | P3-05 |
| AE-08 | Heavy FIFO queue, fix rounds first, green-only extra slot (D0019) | C + Pr | Mi | P3-09 |
| AE-09 | Overlap oldest-first (D0011) | C + M | Pa (`overlapcheck.py`) | P3-10 |
| AE-10 | Governor hysteresis | C + Pr | Pa | P3-11 |
| AE-11 | REST snapshot cache, outage detection | C | Mi | P3-13 |
| AE-12 | Unresolved threads turn PASS to CHANGES; local-cli transport | C | Pa | P3-14 |
| AE-13 | Prompts in files; one `codex_run` | C + M | Mi | P3-08 |
| AE-14 | Queue format; priority skips CHOOSE (D0020) | C | Pa | P3-17 |
| AE-15 | Rules mode per slot; fix escalation from round 3 | C + Pr | Mi | P4-06 |
| AE-16 | `MERGE_APPROVED` switch; deleted-file backup before merge (fail-closed) | C + Pr | Mi | P4-06 |
| AE-17 | Parity: `tests/ci.sh` (12 replays, 7 scenarios, suites) plus missing merge-slot and prep flows | C tests | Mi | P4-07 |
| AE-18 | Read-only shadow with comparison to `aqar-log.txt` | C | Pa (`sup/shadow.sh`) | P4-09 |
| AE-19 | Immutable releases, drain, atomic install | C | E (generations) | P4-11 |
| AE-20 | Network use measured before no-network enforcement | C | Mi | P3-16, P4-08 |
| AE-21 | KPIs from the log (first-pass, gate stats, bot latency) | C | Pa | P1-04, P3-15 |
| AE-22 | Live-only knowledge captured | M docs | Mi | P4-01 |
| AE-23 | RUNBOOK | docs | Mi | P4-11 |
| AE-24 | Known gaps reproduced first, then fixed in separate PRs | process | – | P4-07 |
| OD-1..9 | Owner decisions in force (§brief item 4) | C/process | E (process) | G criteria |

---

## C. Corrections to the current plan (`SHARED-PILOT-PLAN.md` and #109)

1. **Unit count.** The plan says 9/22, the #1 body says 9/22 and its latest comment 10/22. **[V]** The fact is **11/22 closed**. The 22 units are #2-#22 plus #25 (ci-0). Closed: #2, 3, 5, 7, 8, 12, 18, 19, 20, 22, 25. Open: #4, 6, 9, 10, 11, 13, 14, 15, 16, 17, 21. The plan's list "#4, #6, #9-#17, #21, #22" is wrong, because #12 and #22 are closed.
2. **Residuals in closed units.** A6-14 (#3), A2-01 (#5) and A2-10 (#8) are unresolved per #1, yet they appear in no plan. They are added to the audit13 scope (P1-02).
3. **#85 and #21.** #85 is closed, and slices 1a/1b/1c are merged (#105, #107, #138). The remaining work is slices 2-5 (P0-57..63).
4. **Landmines.** The landing guard (#129), `TRUSTED_PR_BASE`, isolation inputs (#115) and central identity slice 1 (#119/#143) are done. Only the central SSH paths remain. #113 is in Phase 2 option B, not Phase 0.
5. **Undeclared closure members.** **[V]** 10 files are in both closures (`gate.sh`, `gate-summary.sh`, `premerge.sh`, `sup/ghwrap.sh`, `sup/patch-id.sh`, `sup/prep/snapshot.py`, `sup/primary-evidence.sh`, `sup/resource-lifetime.sh`, `sup/review-batch.sh`, `sup/shadow.sh`). The verifier accepts only three fixed deltas; the plan names only #94.
6. **800-line rule.** The tooling pilot counts history/generated lines toward its 800 limit, which contradicts the plan. This plan uses 300 hand-written lines (F-6).
7. **Branch protection.** "Branch protection stays" (decision 3) has no basis: `baloot-pilot-tooling` main is unprotected and has 0 rulesets. **[V]** The protection API returns 403 for the integration. Aqar's org ruleset requires 1 approving review, which the self-account cannot give, so Aqar cannot merge without `--admin` today.
8. **Aqar slots.** "8 writer slots": the source has 6 (units prep1-6, governor green 6, docs). The live host runs 8 prep timers. Effective live concurrency depends on the live `governor.py`, which differs from the source (F-3).
9. **Live drift.** Not "4 differ, 3 live-only": 24 differ, 12 `edit_*.py` are live-only, 304 tracked files are absent live (197 tests, 71 docs, 27 deploy, 9 other); the restructure was never deployed.
10. **Hard-coded path count.** "About 88 Aqar files hard-code the path": **[V]** 162 of 524 tracked files do; 77 runtime scripts plus 12 units is about 89.
11. **E01-E15 registry.** **[V]** It is absent from the source and may be live-only. It is not a "proven" piece until P4-01 finds it.
12. **Cloud-review flip.** "Flips PASS to CHANGES after a main merge" is not in the source. The source flips PASS to CHANGES when unresolved threads exist (`aqar-autoreview-cloud.sh:88-98`).
13. **Heavy queue.** Source: 2 slots + 1 green-only + priority (`gate.sh:201-275`), not "2 + 1".
14. **Parity gaps.** "Missing parity: governor, heavy, series-check" is outdated: those suites exist in source `tests/` but are not deployed live. The real gaps are the full merge-slot tick, the prep flows, watchdog, escalation-push, ci-feedback, queue order and autoreview.
15. **Aqar Codex sandbox.** "`danger-full-access` in bwrap": the source uses `workspace-write` with `network_access=true` (`prep.sh:365-370`). The live setting is unverified.
16. **Aqar throughput.** Observed 9-41 merges/day, not "24-29". The 53% first-pass, 38/36 CI, 51 reuses, 547 min/107 starts and 17 overlap figures must be re-derived from live `aqar-log.txt`.
17. **Aqar is "stopped".** Aqar is running. The last stall was 11-14/15 (about 20 h). What is frozen since 11-16 is the `aqar-autopilot` restructure (F-4).
18. **Name coupling.** "341 of 538 non-test files mention baloot; 357 of 662 tests" is outdated. Now 544 of 905 non-test files and 404 of 748 test-directory files mention it. `BALOOT_HOST:-khalidWorks` appears 80 times in 53 non-test files, excluding patches.
19. **Review flow.** "Review: Codex, then pre-qualification, then hosted" is outdated. Now: two reviews (Codex and Sonnet) on the exact head, then the local tier or one hosted run.
20. **Missing landmine.** Python 3.13 `ast.dump` breaks 7 extraction tests (7 failures, 7 errors). The plan does not mention it.
21. **Missing deploy script.** Aqar `deploy/deploy.sh` does not exist.
22. **#109 merge queue.** The list is stale: #130-#143 and #115 are merged. In flight now: #146, #94, #148, #149.

---

## D. Work breakdown

The counts include the PRs in flight. "Who" names the writer; every PR also gets Codex plus Sonnet on its exact head, and a supervisor merges.

### Phase 0: finish repair12

Sealed prerequisite chain: #146 → P0-03 (generic declared revisions). After that, every B-member change carries its own declaration entry and needs no extra verifier PR. **At most one open PR per sealed lane** (P, B, F-watchdog, C), because each one rewrites the same record.

| ID | Unit / finding: remaining scope | Files | PRs | Deps | Risk / Seal | CI | Who |
|---|---|---|---|---|---|---|---|
| P0-01 | Commit regenerated unit-file map; tick A2-15, A3-21, A2-20 JSON part; check A2-16 residual | `docs/engine/repair12-unit-files.json`, #1/#9/#13 | 1 | – | L / – | L | BS |
| P0-02 | #146: declared exact revision `review_batch_sources` | `sup/checks/baloot_wiring_revision.py` | 1 (in flight) | – | H / sealed verifier | H | Pi |
| P0-03 | Generic declared-revision list subsuming #146 (fail-closed on unknown member, hash mismatch, missing history) | same + tests | 1 | P0-02 | H / sealed verifier | H | Pi (issue by BS with expected hashes) |
| P0-04 | #4 A6-19 (a): import #1728 evidence (CI contract, Owner L2742/L2890 chain) | `sup/plan_completion` data | 1 | – | M / – | H | BS |
| P0-05 | #4 A6-19 (b): full Completion journey bound to the evidence; extract a helper so `plan_completion.py` (574) stays ≤600 | `sup/plan_completion.py` | 1 | P0-04 | M / – | H | Pi |
| P0-06 | #6 A2-02: PR-body edit bound to a head GitHub already has | `sup/prep/publication.sh`, `publish-task.sh` | 1 | – | H / P | H | Pi |
| P0-07 | #6 A2-03 and A6-13 (a): `env-credit.sh:57-58` writes the re-gate to its own record; keep the original transcript | `sup/env-credit.sh`, `test_audit8_b8_credit.py` | 1 | – | H / – | H | Pi |
| P0-08 | #6 A2-03 and A6-13 (b): producer/consumer separation | `sup/prep/primary-evidence.sh`, `sup/primary-evidence.sh` | 1 | P0-03, P0-07 | H / P+B+D | H | Pi |
| P0-09 | #6 A2-04 (a): admission/body defect separated from supervisor decision | `sup/prep/writer-verification.sh` | 1 | – | H / P | H | Pi |
| P0-10 | #6 A2-04 (b): frozen-input replay, input-bound receipts | same | 1 | P0-09 | H / P | H | Pi |
| P0-11 | #9 A2-12: narrow the publication mutex and nested deadlines | `prep/publication.sh`, `sup/publication_fence.py` | 1 | P0-06 | M / P | H | Pi |
| P0-12 | #9 A2-13: keep claim/escalation reasons and delivery status | `prep/claims.sh`, `prep/wake-supervisor.sh` | 1 | – | M / P | H | Pi |
| P0-13 | #9 A2-14 (a): one heavy/light and prompt policy | `sup/light_gate_policy.py` | 1 | – | M / – | H | Pi |
| P0-14 | #9 A2-14 (b): `gate.sh` consumes it, net zero lines (554) | `gate.sh` | 1 | P0-03, P0-13 | H / P+B+D | H | Pi |
| P0-15 | #10 A2-17 (a): generic disposition chain module | new `sup/disposition/` | 1 | – | M / – | H | Pi |
| P0-16 | #10 A2-17 (b): refuse unresolved custody | `sup/state-check.sh`, `sup/unhold.sh` | 1 | P0-15 | H / – | H | Pi |
| P0-17 | #10 A2-18 (a): leased central PR-state revision | `sup/claim_snapshot.py` | 1 | – | H / – | H | Pi |
| P0-18 | #10 A2-18 (b): claims use it | `prep/claims.sh` | 1 | P0-17, P0-12 | H / P | H | Pi |
| P0-19 | #10 A2-19 slice 1: #94, no silent truncation | `sup/review-batch.sh` | 1 (in flight) | P0-02 | H / P+B | H | Pi |
| P0-20 | #10 A2-19 slice 2: immutable findings ledger | `sup/review-batch.sh`, new ledger module | 1 | P0-19, P0-03 | H / P+B+D | H | Pi |
| P0-21 | #10 A2-19 slice 3: consumers record the 12/6/8 KB caps explicitly | review consumers | 1 | P0-20 | M / – | H | Pi |
| P0-22 | #10 A2-20: grant validity, supersession, allowance denominator | `sup/watchdog_parts/cycling.py`, `sup/continuation_record.py` | 1 | – | M / F | H | Pi |
| P0-23 | #11 A3-06: retryable scope release | `sup/owner_telegram_parts/` | 1 | – | H / F | H | Pi |
| P0-24 | #11 A3-07: LR119 correction path | owner_telegram | 1 | P0-23 | H / F | H | Pi |
| P0-25 | #11 A3-08: free-text classifier agrees with the authority gate | `sup/owner_channel.py` | 1 | – | H / – | H | Pi |
| P0-26 | #11 A3-09: recover `sending`/`uncertain` | `sup/owner_continuation.py` | 1 | – | H / – | H | Pi |
| P0-27 | #11 A3-12: one incident identity and freshness | `prep.sh` (entry pin), `sup/env-credit.sh` | 1 | P0-07 | H / P | H | Pi |
| P0-28 | #13 A3-19: no mandatory supervisor relays | `prep/wake-supervisor.sh` | 1 | P0-12 | M / P | H | Pi |
| P0-29 | #13 A3-20: stall-diagnosis state in alerts | `sup/watchdog_parts/` | 1 | P0-22 | M / F | H | Pi |
| P0-30 | #13 A3-22: operator docs | `sup/owner-telegram.md` and others | 1 | P0-23..26 | L / – | L | Pi |
| P0-31 | Central SSH 1: `owner_grant` sets the central identity | `prep.sh:76` | 1 | P0-27 | H / P | H | Pi (issue carries the `c4b7ffb` reference code, transcribed by BS) |
| P0-32 | Central SSH 2: remote `claim.sh` | `prep/claims.sh:19,54`, `sup/claim.sh` | 1 | P0-18 | H / P | H | Pi |
| P0-33 | Central SSH 3: `pr_lifecycle` | pr_lifecycle | 1 | – | H / – | H | Pi |
| P0-34 | #14 A4-05 (a): claim refresh via state CAS | `prep/claims.sh` | 1 | P0-32 | H / P | H | Pi |
| P0-35 | #14 A4-05 (b): evidence mirrors via CAS | `prep/mirror-escalation.sh` | 1 | P0-34 | H / P | H | Pi |
| P0-36 | #14 A4-06: explicit central root plus a two-root test | `sup/decision-sync.sh:8-12` (caller `gate.sh:157`) | 1 | – | H / – | H | Pi |
| P0-37 | #14 A4-07 (a): R2 run path | `prep/setup.sh` | 1 | – | H / P | H | Pi |
| P0-38 | #14 A4-07 (b): R3 wiring; retire text rewriting | `prep/setup.sh` | 1 | P0-37 | H / P | H | Pi |
| P0-39 | Extract a helper from `state_generation.py` (556) | `sup/state_generation.py` | 1 | – | M / F if certified [A] | H | Pi |
| P0-40 | #14 A6-08: one release-revision and ownership contract on both hosts | `sup/state_generation.py` | 1 | P0-39 | H / – | H | Pi |
| P0-41 | #14 A4-02 (a): producer type registry | new module | 1 | – | M / – | H | Pi |
| P0-42 | #14 A4-02 (b): the consumer accepts every type | `sup/primary-evidence.sh` | 1 | P0-08, P0-41 | H / P+B+D | H | Pi |
| P0-43 | #15 A4-08: dependency closure before central install | cmdlink payload | 1 | – | H / C | H | SS |
| P0-44 | #15 A4-09 (a): owner evidence travels with decision bytes | `sup/decision-sync.sh` | 1 | P0-36 | H / – | H | Pi |
| P0-45 | #15 A4-09 (b): consumer | `sup/sync_dispatch.py` | 1 | P0-44 | H / – | H | Pi |
| P0-46 | #15 A4-10: worker markers by identity and freshness | prep markers | 1 | – | M / P | H | Pi |
| P0-47 | #16 A4-12 (a): immutable payload identity | `sup/cmdlink/sync-payload.sh` | 1 | P0-43 | M / C | H | SS |
| P0-48 | #16 A4-12 (b): wire capture and release from the same payload | cmdlink | 1 | P0-47 | M / C | H | SS |
| P0-49 | #16 A4-14: wire `decision_inventory.verified`; failed-pull and partial tests | `sup/decision_inventory.py` and consumers | 1 | – | M / – | H | Pi |
| P0-50 | #16 A4-15: crash-durable generation install (fsync, pointer rename) | `sup/state_generation.py` | 1 | P0-40 | M / – | H | Pi |
| P0-51 | #16 A4-16: autonomous lesson recovery and reader checks | lessons readers | 1 | – | M / – (frozen debt files untouched) | H | Pi |
| P0-52 | #17 A4-17: serial command budgets | cmdlink | 1 | P0-48 | M / C | H | SS |
| P0-53 | #17 A4-18: durable receipt per request | cmdlink | 1 | P0-52 | M / C | H | SS |
| P0-54 | #17 A4-19: installed protocol identity | cmdlink | 1 | P0-53 | M / C | H | SS |
| P0-55 | #17 A4-20 slice 2: #149, watchdog detector 11 | `watchdog.py` (597, stays 597) | 1 | – | M / F | H | Pi |
| P0-56 | #17 b4-extra: 5 documentation P2s, batched | docs | 1 | – | L / – | L | Pi |
| P0-57 | #21 A6-21 (2a): move `sup/task-publish.py` into a subpackage (rename only) | `sup/task_publish/` | 1 | – | L / – | H | Pi |
| P0-58 | #21 (2b): Task GO protocol | `sup/task_publish/` | 1 | P0-57 | M / – | H | Pi |
| P0-59 | #21 (3): terminal close | `sup/task_close/` | 1 | P0-58 | M / – | H | Pi |
| P0-60 | #21 (4a): wire into prep | `sup/prep/*` | 1 | P0-59 | H / P | H | Pi |
| P0-61 | #21 (4b): wire into the merge slot | `sup/baloot/active-slot.sh` | 1 | P0-59, P0-03 | H / B+D | H | Pi |
| P0-62 | #21 (4c): wire into claim, plan and cloud-review | `sup/claim.sh`, plan, `sup/cloud_review/` | 1 | P0-59 | M / – or F | H | Pi |
| P0-63 | #21 (5): explicit refusal on sknana | task_close | 1 | P0-62 | M / – | H | Pi |
| P0-64 | #148: batched follow-ups | tests | 1 (in flight) | – | L / – | L | Pi |
| P0-65..70 | Batched P2 follow-ups. [A] 1 batch per ~10 merges (the #147/#148 cadence); 3 are tests-only | various | 6 | – | L-M | 3 L + 3 H | Pi |

**Phase 0 total: 70 PRs** (7 local, 63 hosted).

### Phase 1: audit13, polish, Baloot landing and resume

| ID | Title | Files / areas | PRs | Deps | Risk / Seal | CI | Who |
|---|---|---|---|---|---|---|---|
| P1-01 | Freeze audit head H0 = main after P0 | – | 0 | Phase 0 | – | – | BS |
| P1-02 | audit13: A1-A6 plus residuals A6-14, A2-01, A2-10; commit prompts and report | `docs/engine/audit13/` | 1 | P1-01 | – | L | BS |
| P1-03 | Polish until 0 P0, 0 P1, 0 blocking P2. [A] 10-25 blocking findings at about 1.2 PRs each; audit12 found 127 on an unrepaired surface | per finding | **12-30** | P1-02 | H / mixed | 75% H | Pi |
| P1-04 | First-pass merge metric (`kpi-firstpass` semantics: cohort, conflict-only rounds excluded) | new `sup/metrics/firstpass.py` | 1 | – | L / – | H | Pi |
| P1-05 | #100: run duration and diff size per pilot task | `sup/engine/tooling-pilot.sh` | 1 | – | L / – | H | Pi |
| P1-06 | Landing prerequisites: main baseline <12 h, devtools = source, 13 generations present (else bootstrap path) | khalidWorks | 0 | P1-03 | H | – | BS |
| P1-07 | Guarded landing: `land.sh --dry-run --evidence`, real landing, `--check-live`, verified `ap3-sync` | khalidWorks, Suknana | 0 | P1-06 | H | – | BS + SS |
| P1-08 | Resume order: pilot (`STOP`, `BALOOT2_SHADOW`), timers, `ap3-enable 1`, then `sup/unhold.sh 1726` last | ops | 0 | P1-07 | H | – | O |
| P1-09 | One slot for 48 h, measure first-pass, widen on owner approval | ops | 0 | P1-08, P1-04 | M | – | O + BS |
| P1-10 | #1726 outside-sandbox repro before unhold | product | 0 | P1-08 | M | – | BS |

**Phase 1 total: 15-33 PRs** (hosted 11-25).

### Phase 2: generalise in place (no behaviour change)

Every PR keeps the P2-01 parity snapshot identical. The Phase 2 merges begin after the P1-07 landing [A: protects the audited landing candidate]. Writing and review may start earlier.

| ID | Title | Files / areas | PRs | Deps | Risk / Seal | CI | Who |
|---|---|---|---|---|---|---|---|
| P2-01 | Parity harness: effective-config snapshot plus golden decisions for the Baloot profile | `sup/tests/engine_parity/` | 1 | P1-07 | M / – | H | Pi |
| P2-02 | Profile schema v2 (`profile.env` + `policy.json`, stdlib validator, no-default identity) | `sup/engine/pilot_profile.py`, `profile_schema.py` | 2 | P2-01 | M / – | H | Pi |
| P2-03 | Baloot profile values plus a test that they equal today's constants | `profiles/baloot-platform/` | 1 | P2-02 | L / – | H | Pi |
| P2-04 | Shell export; runtimes read the profile | `sup/engine/pilot-profile.sh`, `sup/prep/runtime.sh` (P), `sup/baloot/runtime.sh` (B+D) | 2 | P2-03 | H / P, B | H | Pi |
| P2-05 | Central host without default: `sup/prep` (58 occurrences), then the rest (22) | 30 + 14 files | 2 | P2-04 | H / P, B, F | H | Pi |
| P2-06 | Paths, slug, models, IP to profile; one PR each: `sup/prep`, `sup/baloot`, pinned entries, watchdog+autoreview, `sup/*.sh`, `sup/*.py`, `sup/*_parts`, prompts | per area ([V] about 580 non-test lines outside `companion/`) | 8 | P2-05 | H / P, B, F | H | Pi |
| P2-07 | Sealed registry and `seal.py verify-all/regen` | `sup/checks/` | 2 | P0-03 | H / sealed | H | Pi |
| P2-08 | `ast.dump` normalisation for 3.12/3.13 | `sup/checks/function_extraction.py` and peers | 1 | P2-07 | H / sealed | H | Pi |
| P2-09 | Hook API, `module.json`, boundary test (core imports no module file) | `sup/engine/hooks.py` | 2 | P2-02 | M / – | H | Pi |
| P2-10 | Baloot adapters: gate discovery and prerequisites; packet/LIBRARY_ADMISSION and task source; review rules and governance | `projects/baloot/hooks/` | 3 | P2-09 | H / P | H | Pi |
| P2-11 | Split engine and project tests: discovery support, then 4 rename-only batches (about 100 files each) | `sup/selftest.sh`, `projects/baloot/tests/` | 5 | P2-09 | M / – | 1 H + 4 L | Pi |
| P2-12 | #113 option B: `.gitignore` from the landing runtime sets, with a drift test | `.gitignore`, `sup/landing_parts/` | 1 | – | M / – | H | Pi |
| P2-13 | Installer: unit renderer (byte-equal to `units/`), dry-run, apply/rollback | `sup/engine/install.py`, `sup/engine/units/*.in` | 3 | P2-03 | M / runtime-entry inventory | H | Pi + BS (inventory) |
| P2-14 | Governor: `PRODUCTION` and levels from the profile | `governor.py` | 1 | P2-04 | M / – | H | Pi |
| P2-15 | Labels, trackers, ruleset, checks, instruction files, trailers to the profile | ghwrap callers, prep | 2 | P2-04 | M / P | H | Pi |
| P2-16 | Owner-reserved, high-risk, immutable and hold matcher from data | matcher | 1 | P2-02 | H / P | H | Pi |
| P2-17 | Merge policy keys (transport, method; `--admin` refused) | `sup/baloot/active-slot.sh` | 1 | P2-04 | H / B+D | H | Pi |
| P2-18 | Owner channel and Telegram paths from the profile | `baloot.sh tg()` (entry pin), `owner_telegram` | 1 | P2-04 | M / B, F | H | Pi |
| P2-19 | Tooling pilot counts hand-written lines (300) | `sup/engine/tooling-pilot.sh` | 1 | F-6 | M / – | H | Pi |
| P2-20 | Retire 92 one-off `patch-*.py` (reachability proof, deletion only) | `sup/patch-*.py` | 1 | – | L / – | H | Pi |
| P2-21 | Docs: `ENGINE.md`, `PROFILE.md`, `MODULES.md` | `docs/engine/` | 2 | P2-09 | L / – | L | BS |
| P2-22 | Companion host constants (Windows paths, `192.168.100.100`, SSH port) to the profile | cmdlink, `workload-admission.sh:21` | 1 | P2-04 | H / C, P | H | SS |
| P2-23 | Batched follow-ups [A] | various | 4 | – | L | 2 L + 2 H | Pi |
| P2-24 | Library-first gate for engine PRs (owner F-6): every PR that adds generic logic records `LIBRARY_ADMISSION` (need, library@installed version, exact API, docs receipt, calling file) before code; the review checks it; a missing library becomes a dependency request, never a hand-written substitute | `docs/engine/`, `sup/engine/tooling-pilot.sh` prompt, review checklist | 1 | – | M / – | H | Pi |
| P2-25 | Shared library docs for the tooling pilot: a pilot-tooling index (Python 3.12 stdlib, bash, git, gh, systemd) built like `index-libs.sh` into a local docs-mcp-server store; the sandboxed writer gets the read-only local docs MCP (no network), as Aqar's writers already do; the store path is a profile key | profile schema, `sup/engine/tooling-pilot.sh`, index script | 2 | P2-02 | M / – | H | Pi + BS |

**Phase 2 total: 51 PRs** (43 hosted, 8 local), including P2-24 and P2-25 added by owner decision F-6.

### Phase 3: port the proven Aqar pieces (into core, profile-gated, default = today's Baloot behaviour)

| ID | Title | Aqar source | PRs | Deps | Risk / Seal | CI | Who |
|---|---|---|---|---|---|---|---|
| P3-01 | Draft-first CI: `ready-at`, rollup filter, `release_draft`, `undraft-pending` | `aqar.sh:216-298`, D0017 | 3 | P2-17 | H / B+D | H | Pi |
| P3-02 | Self-gate pass reuse: identity key, record and reuse in the gate, in-session host | D0005/6/9/16, `gate-summary.sh:60-68`, `self-gate-host.sh` | 3 | P2-10 | H / P+B+D | H | Pi |
| P3-03 | `merge_gate` order: fresh head = CI head, author-id marker latest wins, nightly scan ≤30 h | `mergegate.sh:65`, D0013-15/22/23 | 2 | P3-01 | H / B+D | H | Pi |
| P3-04 | Escalation push and Telegram fallback; SID from a file; dedup state in the data dir | `sup/escalation-push.sh` (FINDINGS #4) | 2 | P2-18 | M / – | H | Pi |
| P3-05 | Writer gate summary (≤200 lines, PASS/FAIL/INFRA, 15/25 lines) | `gate-summary.sh:6` | 1 | – | M / P+B | H | Pi |
| P3-06 | Error registry E01-E15 **only if P4-01 finds it live** | live | 0-1 | P4-01 | L / – | H | Pi |
| P3-07 | ci-feedback: learned fixes staged, outage excluded | `sup/ci-feedback.sh` | 1 | P3-13 | M / – | H | Pi |
| P3-08 | Prompts in files, digest-pinned: loader; prep prompts; review/gate prompts | inline heredocs | 3 | P2-10 | H / P+B | H | Pi |
| P3-09 | Heavy FIFO queue with fix-first ordering, priority slot, green extra slot | `gate.sh:201-275`, D0019 | 2 | P2-14 | M / P | H | Pi |
| P3-10 | Overlap core and classifier hook (max-wait per F-10) | `sup/overlap.py`, D0011 | 2 | P2-09 | M / – | H | Pi |
| P3-11 | Governor hysteresis table | `governor.py:107` | 1 | P2-14 | M / – | H | Pi |
| P3-12 | Durable post-merge queue; merge-error recovery via PR-commit association | D0018, `aqar.sh:481+` | 1 | P3-03 | H / B+D | H | Pi |
| P3-13 | REST PR snapshot cache (50 s); GitHub outage detection | `sup/pr-snapshot.sh`, `gh-outage.py` | 2 | – | M / – | H | Pi |
| P3-14 | PASS with unresolved threads becomes CHANGES; `local-cli` reviewer transport | lesson 26, D0021/24/26 | 2 | – | H / – | H | Pi |
| P3-15 | Metrics: gate stats, bot latency, round causes, CI minutes | `sup/*.py` KPIs | 1 | P1-04 | L / – | H | Pi |
| P3-16 | Writer network-use measurement tool (bwrap netns log) | new | 1 | – | M / – | H | Pi |
| P3-17 | Queue format (priority, held, `after-<pr>`) and the successor hook | D0020 | 2 | P2-09 | M / P | H | Pi |
| P3-18 | Baloot enablement, one owner-approved switch each: draft-first, reuse, heavy queue, escalation push | `profiles/baloot-platform/` | 4 | each port | M / – | H | BS + O |
| P3-19 | Batched follow-ups [A] | various | 3 | – | L | 1 L + 2 H | Pi |

Not ported: `p2defer` (owner P2 rule instead), per-tick snapshot (`run-landed` is stronger), `--admin`.

**Phase 3 total: 36-37 PRs** (35-36 hosted). The range depends only on P3-06.

### Phase 4: Aqar migration (live→source sync first; owner approves each step)

| ID | Title | Files / areas | PRs | Deps | Risk / Seal | CI | Who |
|---|---|---|---|---|---|---|---|
| P4-00 | Owner answers F-2, F-3, F-4, F-5, F-9 | – | 0 | – | – | – | O |
| P4-01 | Live inventory: hash manifest; classify 24 diffs, 12 `edit_*.py`, 8 timers, untracked config, sandbox flags; capture live-only knowledge | `aqar-autopilot/docs/live-sync/` | 1 | P4-00 | M / – | aqar `tests/ci.sh` | AS |
| P4-02 | Live→source sync PRs: `aqar.sh`+`mergegate.sh`; `gate.sh`+`heavy.sh`; `governor.py`+`pr-size.py`; 2 autoreview scripts; sup scripts ×2; `edit_*.py` disposition; prep7/8 units; `standing-lessons.md` (owner-approved `rules*`). [A] each file's live diff is ≤150 lines; larger ones split | `aqar-autopilot` | **9-12** | P4-01 | H / – | aqar local | AS |
| P4-03 | Live-edit freeze: hotfixes only through a PR from now on | ops | 0 | P4-02 | – | – | O + AS |
| P4-04 | Aqar profile (every §A2 key, owner decisions #1440, deploy #1124 untouchable) | `profiles/aqar/` | 1 | P2-02 | M / – | H | Pi |
| P4-05 | Aqar module: gate 3, regen/resolvers 2, overlap 1, task sources 2, A1 1, size 1, `verify_domain` 1, prompts 3, lessons 1 | `projects/aqar/` | 15 | P2-09, P4-02 | H / module seal init | H | Pi (from AS-written issues; `rules*` owner-approved) |
| P4-06 | Core features: rules mode per slot; `MERGE_APPROVED`; deleted-file backup; pause issue; caps and round-3 self-triage; `REVIEWER RECEIPT` and `MUST_PASS` | core | 6 | P3 | H / P+B+D | H | Pi |
| P4-07 | Parity: adapter; replays; scenarios; suites; merge-slot tick 2; prep flows 2; watchdog/escalation/ci-feedback; queue and overlap | `projects/aqar/tests/` | 10 | P4-05, P4-06 | M / – | L (tests-only) | Pi |
| P4-08 | Isolation adapter: PG port ranges, node_modules cache key, network policy from the P3-16 measurement | core and profile | 2 | P3-16 run | H / – | H | Pi |
| P4-09 | Shadow mode: `ghwrap` write-deny, generalising `sup/shadow.sh`; comparator against `aqar-log.txt` | `sup/shadow.sh` (P+B), new comparator | 2 | P4-07 | H / P+B+D | H | Pi |
| P4-10 | Shadow run, 7 days, on the Aqar host | ops | 0 | P4-09 | M | – | AS |
| P4-11 | Cutover tooling: adopt in-flight PRs, labels and queue; single-engine lock; Aqar `RUNBOOK.md` | core, docs | 3 | P4-09 | H / – | 2 H + 1 L | Pi + AS |
| P4-12 | Merge policy per F-2 (profile switch after the owner changes the ruleset) | `profiles/aqar/` | 1 | F-2 | H / – | H | O + AS |
| P4-13 | Cutover: stop old timers, land a generation, enable the engine one slot at a time | ops | 0 | P4-10, P4-11 | H | – | O + AS |
| P4-14 | Batched follow-ups [A] | various | 4 | – | L | 2 L + 2 H | Pi |

**Phase 4 total: 54-57 PRs.** Of these, 10-13 are in `aqar-autopilot` and 44 are engine PRs (31 hosted, 13 local).

### Phase 5: third-project readiness

| ID | Title | PRs | Deps | Risk | CI | Who |
|---|---|---|---|---|---|---|
| P5-01 | `projects/_template/` with fail-closed hooks and conformance tests | 1 | P2-09 | M | H | Pi |
| P5-02 | `install.py new` and `doctor` (repo, labels, ruleset, checks, host, ports, secrets) | 2 | P2-13 | M | H | Pi |
| P5-03 | Synthetic fixture project end-to-end (mock GitHub): install → shadow → writer → merge | 2 | P5-01, P5-02 | M | H | Pi |
| P5-04 | `docs/engine/ONBOARDING.md` | 1 | P5-02 | L | L | BS |
| P5-05 | Core leak test with a shrinking allowlist | 1 | P2-06 | M | H | Pi |
| P5-06 | Rename `baloot.sh`→`merge.sh` and `sup/baloot/`→`sup/merge/` with closure regeneration and a compatibility alias | 2 | P4-13 | H / P+B | H | Pi |

**Phase 5 total: 9 PRs** (8 hosted).

### Final acceptance

FA-01: acceptance report against §G, close #1 and #109. **1 PR, local, BS.**

---

## E. Critical path, parallelism, schedule

**Totals.**

| Phase | PRs | Hosted PRs |
|---|---|---|
| 0 | 70 | 63 |
| 1 | 15-33 | 11-25 |
| 2 | 51 | 43 |
| 3 | 36-37 | 35-36 |
| 4 | 54-57 | 31 (plus 10-13 in the Aqar repo) |
| 5 | 9 | 8 |
| FA | 1 | 0 |
| **Total** | **236-258** | **191-206** |

**Hosted runs:** 207-223 base hosted PR runs; with a 10% rerun rate and rounding up, **228-246 billed runs**, about **152-164 billed hours** at 40 minutes each (reconciled with Luna, D15).

**Capacity.** At about 15 merges a day, hosted demand is about 13 runs × 40 min ≈ 8.7 h/day against a ceiling of about 36 runs. **Review bandwidth binds, not CI.**

**Critical path (calendar days from D1 = 2026-11-17):**
1. **Phase 0, D1-D5** (70 PRs). The P lane (about 22 PRs) is serial; the C lane (SS) and the unsealed PRs run in parallel to it.
2. **audit13, D6-D7.**
3. **Polish, D8-D9.**
4. **Landing and resume, D10.** Baloot runs one slot from D10. P1-09 overlaps Phase 2.
5. **Phase 2, D10-D13.**
6. **Phase 3, D14-D16.**
7. **Phase 4 engine PRs, D17-D19.**
8. **Shadow run, D20-D26.** Phase 5 runs in parallel.
9. **Cutover, D27.**
10. **Aqar 7-day acceptance window, D28-D34.**
11. **Final acceptance on D35, which is 2026-12-21.**

Without the acceptance window, the engine work completes about D27 (2026-12-13).

**Parallel tracks off the critical path:**
- P4-01 and P4-02 (Aqar repo, AS) can start as soon as the owner answers F-4 and F-5, on D1 at the earliest.
- P3-16 measurement runs on the Aqar host after the tool merges.
- Phase 2 and 3 issues can be written and reviewed during audit13.

---

## F. Risks and owner decisions needed

**Owner answers (2026-11-17):**
- **F-1:** approved option (a), full protection with a dedicated GitHub App (2026-11-17), from Luna's study.
  - **Ruleset on `main`:** one repository ruleset with no bypass. It requires:
    - a pull request, with 0 approvals;
    - the status `pilot-gate`, which only the App may publish; strict up-to-date is **off**, to avoid re-running billed CI after every merge;
    - resolved conversations;
    - linear history.

    It blocks force pushes and deletion.
  - **Publishing `pilot-gate`:** both the hosted workflow and the local qualification publish it through the App, on the exact head. The workflow gets one global concurrency group.
  - **Order of steps:**
    1. The code PR, while `main` is still unprotected.
    2. The owner creates and installs the App and stores its key. The key is never sent in messages.
    3. Prove a hosted and a local status on exact test heads.
    4. Activate the ruleset.
    5. Read back the effective rules, and test one SHA-bound merge.
- **F-2:** option (a). `--admin` stays until cutover; then 0 required approvals, with required checks and engine receipts.
- **F-3:** **8** Aqar writer slots are authoritative. Source must be synced to the live 8 (P4-02).
- **F-4:** "the stopped Aqar project" means the Aqar project on GitHub (`KhalidWorks/Aqar`). It is studied as a source in this plan (product requirements).
- **F-5:** approved. Do not deploy the frozen restructure `f026f1c`; sync live into source and use its tests as parity.
- **F-6:** approved: 300 hand-written lines, with generated seals listed and verified. **Condition: library-first.** Engine code relies on existing, installed libraries and on the shared library documentation on khalidWorks that Aqar and Baloot already use: the local docs-mcp-server indexes `~/work/aqar-docs-mcp` and `~/work/baloot-docs` (pinned docs-mcp-server 3.4.1, local SQLite FTS, telemetry off, no keys), built by their `index-libs.sh`. This adds plan items P2-24 and P2-25 below.
- **F-8:** approved: about 152-164 hosted hours.
- **F-11:** approved with a change: the shadow window ends after **7 days or 150 Aqar merges, whichever comes first**, plus 100% agreement on merge-gate verdicts and escalations, at least 95% agreement on candidate choice, and every difference explained.

**Questions for the owner:**

- **F-1. Branch protection on `baloot-pilot-tooling` main.** Decision 3 assumes protection, but none exists. Do you approve a ruleset with these rules?
  - PR required, linear history, no force-push, no deletion, no bypass actors.
  - One required status, `pilot-gate`. The hosted job sets it, or `local-qual.sh` posts it on the exact head for local-tier PRs.
- **F-2. Aqar `--admin` during migration.** Aqar's org ruleset requires 1 approval that the self-account cannot give, so removing `--admin` needs a ruleset change. Choose one:
  - (a) keep `--admin` until cutover, then set required approvals to 0 with required checks plus the engine receipts, like Baloot;
  - (b) a separate reviewer bot account approves only after both reviews pass;
  - (c) a permanent Aqar exception.

  Recommendation: (a), with the switch at P4-12.
- **F-3. 8 vs 6 Aqar slots.** The live host has 8 prep timers; the source has 6 and governor green 6. Which is authoritative, and is the live green level 8?
- **F-4. "The stopped Aqar project".** What did you mean? Aqar merges 9-41 PRs a day. Options:
  - (a) the 11-14/15 stall;
  - (b) the restructure frozen since 11-16;
  - (c) production not yet promoted (#1124);
  - (d) you want Aqar stopped now.
- **F-5. The frozen Aqar restructure (`f026f1c`).** Should it be deployed? Recommendation: **no**. Sync live into source (P4-02), use its 197 tests as parity, and migrate straight to the shared engine; deploying it would change production for code that is about to be replaced.
- **F-6. PR size.** Confirm the 300-line cap and its counting rule: verbatim history copies, regenerated seals and pure renames are excluded but listed. Today's rule is 800 lines.
- **F-7.** May PRs that add only inactive profile or module data (no Baloot runtime loads them) use the local tier?
- **F-8. Billed CI budget.** Approve about 152-164 hosted hours (228-246 runs), and name who can authorise an overrun.
- **F-9. Aqar isolation.** After measurement, choose strict no-network with pre-fetch, or a per-host egress allowlist (npm, Context7)?
- **F-10. Overlap guard.** Approve a maximum wait for the overlap guard; it is pending in Aqar.
- **F-11. Shadow pass criteria.** Proposal:
  - 7 days and ≥150 Aqar merges observed;
  - 100% agreement on `merge_gate` verdicts and escalation files;
  - ≥95% agreement on candidate choice;
  - every disagreement explained.
- **F-12.** What is the Baloot first-pass target that unlocks a second slot? Aqar's target is 80%.
- **F-13.** May the tooling pilot write sealed-verifier logic (P0-03, P2-07, P2-08) from supervisor-written issues, or must a supervisor author those PRs?
- **F-14.** Should Aqar's `p2defer` be replaced by your P2 rule after migration?

- **F-15. Reviewer identities.** Confirm Codex + Sonnet as the exact-head pair for both Baloot and Aqar, and the authenticated reviewer accounts/transports each profile names.
- **F-16. Final rename and cutover gates.** Confirm when the generic rename (P5-06) happens and that each Baloot/Aqar operational cutover needs your explicit go.

**Risks and mitigations:**

| Risk | Mitigation |
|---|---|
| Sealed-record churn and conflicts | One open PR per sealed lane; P0-03 generic declarations; `seal.py` regeneration only |
| Near-cap files (`watchdog.py` 597, `plan_completion.py` 574, `state_generation.py` 556, `gate.sh` 554) | Extraction first; net-zero edits |
| Knowledge only on khalidWorks | P0-01, P1-02 commit it; BS transcribes `c4b7ffb` into issues |
| Aqar live drift | P4-03 freeze; re-hash at shadow and cutover |
| Two engines on one repo | Single-engine lock (P4-11) |
| Python 3.13 hosts | CI pinned to 3.12.16; P2-08 |
| Review bandwidth | Batched P2s; ≤3 `pilot:ready` |
| audit13 yield too high | Re-plan above 30 PRs |

---

## H. Reconciliation with Luna (round 2, 2026-11-17)

The owner asked the supervisor and Luna to study all four sources and draw up the complete plan together. Both wrote independent plans first; Luna then checked 20 differences (D1-D20) against the four repositories, the pre-fetched issue bodies and the read-only live Aqar tree, and answered each with evidence. The full log is kept on khalidWorks (`~/work/plan-luna/luna-plan-v2.md`, section 8).

| Item | Outcome |
|---|---|
| D1 PR count | Luna moved from one PR per unit (68 + unknowns) to one PR per finding/slice: Phase 0 = 63 slices + 6 P2 batches. The 233-255 total stands. |
| D2 line rule | Agreed: 300 hand-written lines including tests; regenerated seals, verbatim history and pure renames listed and verified separately (owner F-6). |
| D3 a-t missing work | All 20 items accepted (q modified: `MERGE_APPROVED`/receipts are profile-gated, and the merge path is an owner choice, F-2). |
| D4, D5 sizing | Accepted: 48 generalisation PRs; Aqar module 15 + 6 core features + 10 parity. |
| D6-D8, D10, D12, D13 facts | Luna accepted the supervisor's current measurements and source corrections. |
| D9 Aqar throughput | Baseline window to be taken from live `aqar-log.txt`, not one daily figure (F-11). |
| D11 live-only files | Neither side can name an exact three-file set; P4-01 must produce a bounded manifest naming every live-only executable and caller. |
| D14 Aqar ruleset / `--admin` | Owner decision (F-2). |
| D15 CI budget | Recomputed: 228-246 billed runs, 152-164 hours (F-8). |
| D16 calendar | Agreed as estimates bound by review bandwidth: engine about 2026-12-13, with Aqar acceptance about 2026-12-21. |
| D17 shadow criteria | Luna adopts the stricter proposal (7 days, >=150 merges, 100% gate/escalation, >=95% candidate choice); owner confirms (F-11). |
| D18 order | Agreed: port Aqar mechanisms into core, profile-gated with Baloot defaults unchanged, before the Aqar migration. |
| D19 frozen restructure | Agreed: do not deploy `f026f1c`; sync live into source, use its tests as parity, migrate straight to the shared engine (F-5). |
| D20 owner questions | Merged into F-1 to F-16 above. |

No substantive disagreement remains between the two planners. The open items are owner decisions (F-1 to F-16), not planner disagreements.

---

## G. "100% done" acceptance criteria (all measurable)

1. **repair12:** #2-#22 and #25 are closed (22/22), every finding is ticked with a merged PR link, and A6-14, A2-01 and A2-10 each have a merged PR or an owner disposition. #1 is closed.
2. **audit13** on the frozen head reports 0 P0, 0 P1 and 0 blocking P2. On the landed head: E2E 26/26 PASS, `expected-failures.json` = `{}`, selftest 20/0, full discovery with no new failures.
3. **Baloot production:** the landed generation's tree hash equals a reviewed main SHA; `--check-live` passes; the `ap3-sync` receipt is verified; 7 consecutive days with 0 manual device edits; the first-pass rate is reported daily and meets the F-12 target; #1726 is resolved.
4. **No project literal in core:** the leak test reports 0 hits outside `profiles/` and `projects/`, and the allowlist is empty.
5. **Profiles:** the loader refuses a profile missing any identity key (test per key); every schema key is read by at least one core file; no identity key has a default (static test).
6. **Sealed records:** 100% are listed in the registry; `seal.py verify-all` passes on 3.12.16 and 3.13.
7. **Aqar:**
   - the live tree equals the landed generation's hash manifest (0 untracked executables, 0 `edit_*.py`);
   - the shadow run met the F-11 criteria;
   - after cutover, 7 days at or above the pre-cutover 14-day median merges per day (from `aqar-log.txt`), first-pass no lower than baseline, 0 stalls over 4 h;
   - merges follow the F-2 policy.
8. **Parity:** Aqar's `tests/ci.sh` suites and the P4-07 tests pass against the shared engine, and Baloot's record tests (`test_prep_wiring_parts`, `test_baloot_current_wiring` and the 12 extraction tests) pass.
9. **Third project:** the fixture runs from install to a merged PR in CI with 0 core diffs, and `doctor` passes.
10. **Process:** main is protected per F-1; there are 0 `--admin` merges in the engine repo and in Baloot; every merged PR has two exact-head reviews and its CI-tier evidence.
11. **Documentation:** `ENGINE.md`, `PROFILE.md`, `MODULES.md`, `ONBOARDING.md` and the Aqar `RUNBOOK.md` are merged.

---

## Summary

1. One engine: core mechanisms, data-only profiles (about 95 keys in 8 groups, identity keys without defaults) and `projects/<name>` modules behind 14 fail-closed hooks.
2. repair12 is 11/22 closed (not 9 or 10). The 11 open units need 70 PRs, including 4 in flight; sealed work is serialised per lane after a generic declared-revision verifier (P0-03).
3. Phase 1 is audit13 (prompts committed), 12-30 polish PRs, a guarded landing, the owner's resume order and one slot with a measured first-pass rate.
4. Phase 2: 48 behaviour-preserving PRs (profile v2, ~580 identity lines, sealed registry, 3.13 fix, hooks, tests split, installer).
5. Phase 3 ports 17 Aqar mechanisms (36-37 PRs), each profile-gated, with Baloot enablement switched on separately by the owner.
6. Phase 4: live→source sync first, then Aqar profile, module, parity, 7-day shadow, cutover (54-57 PRs).
7. Phase 5: template, `doctor`, fixture project, leak test, renames (9 PRs).
8. Total 236-258 PRs (233-255 before the F-6 library-first items), about 231-250 billed hosted runs (~154-167 hours); review, not CI, limits throughput.
9. Done by about 2026-12-13 (engine), or 2026-12-21 including the 7-day Aqar acceptance window.
10. Open owner questions that block work: branch protection, Aqar `--admin` and its approval ruleset, 8 vs 6 slots, what "stopped" means, and whether to deploy the frozen restructure (I recommend not).
