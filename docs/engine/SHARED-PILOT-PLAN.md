# Shared pilot plan: one engine for Baloot, Aqar and future projects

Approved by the owner on 2026-11-16 («اعتمد توصياتك الست وابدأ التنفيذ»). Built from
the Suknana, Aqar and Baloot supervisors' inputs (draft 3 with both supervisors'
corrections). Owner decisions are listed first; tracking issue: "Shared pilot engine".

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

## Goal

`baloot-pilot-tooling` becomes one pilot engine. Each project is a profile plus,
where needed, a project module. Baloot is the first user, Aqar migrates later,
and a new project needs only an install step and a profile.

## Facts this plan rests on

- `baloot-pilot-tooling` and `aqar-autopilot` share one design (prep.sh, gate.sh,
  mergegate.sh, watchdog, governor.py, heavy.sh; baloot.sh <-> aqar.sh).
- Baloot: repair12 tracker #1 is 9/22 closed. Live pilot paused until repair12,
  audit13 and polish are done; then one guarded landing through `sup/land.sh` to
  Suknana. The new code has 0 production days.
- Aqar: production, 24-29 merges a day, 8 writer slots plus 1 merge slot. The live
  directory is not a git repository and differs from `aqar-autopilot-src`
  (4 files differ, 3 live-only files). First-pass success is 53% (target 80%).
- Name coupling: 341 of 538 non-test Baloot files mention "baloot" (mostly names,
  paths, variables); about 88 Aqar files hard-code the Aqar path. Generalisation is
  wide but mostly mechanical.

## Phases

### Phase 0: finish repair12 (now)
- Close the 13 open units: #4, #6, #9-#17, #21, #22. #86 closes #22. #85 is being
  redone as small PRs for #21 (slice 1a PR #105, 1b PR #107).
- Order by file overlap, not by unit number: the unit file map
  (`repair12/unit-files.json`) is stale after the prep.sh/baloot.sh split; regenerate
  it with the read-only `repair12/split/regen_unit_files.py` first. Its last result:
  only two or three units can run in parallel (shared plan_remedy.py,
  health_invariants.py, mergegate.sh and owner-channel files).
- Implementer: the sandboxed Suknana tooling pilot, with self-contained issues that
  carry the audit12 finding text. Review: Codex on the exact head, then local
  pre-qualification, then one hosted `pilot-qualification` run.
- Known landmines to clear in this phase:
  1. Companion landing guard: the dry-run landing of main `99ed7ca` was refused
     with `first companion landing changes reviewed override: sknana-tools/cmdlink.sh`.
     The intended fix was #26 (b4-u3), closed without merge on 2026-11-14.
     Owner decision 1: Suknana supervisor.
  2. `TRUSTED_PR_BASE` must be supplied to selftest in every context (landing.py, CI).
  3. Central-host identity: `Owner.checkpoint` needs `BALOOT_HOST=khalidWorks`. The
     central SSH paths (owner_grant in prep.sh, pr_lifecycle, claim.sh,
     decision-sync) do not set it (open Codex P1 from #26).
  4. New `sup/<dir>/` folders hidden by the shared info/exclude (needs `git add -f`);
     fix through `.gitignore`.
  2b. Isolation inputs: `test-isolated.sh` needs `PILOT_CODEX_INSTALL`,
     `PILOT_TEST_HOST_HOME`, `PILOT_TEST_HOST_CONFIG`; on main `landing.py` does not
     derive them (they must come from the real account, not the caller's
     environment).
     Unpushed reference work for (2), (2b), (3) and #15 exists on khalidWorks:
     `/home/khalid/work/repair12-wt-b3`, branch `repair12-b4u3`, head `c4b7ffb`
     (round 7 `228ec9c` plus an old main merge): `BALOOT_HOST=khalidWorks` in the
     eight central units, isolation inputs derived in `landing.py`, anonymous
     custody in `state_generation.py`, with tests. Not finished: the central SSH
     paths and `TRUSTED_PR_BASE` from `landing.py`. Suknana reads it and ports it
     as reviewed PRs.
  5. Sealed records: change only by regenerating with the verifiers
     (`verify_prep_extraction.py` and peers), never by hand-editing hashes. A
     declaration the verifier lacks (#94) needs its own reviewed verifier PR.

### Phase 1: audit13, polish, Baloot resumes on the current engine
- Re-run the audit (audit13), polish until clean and E2E all PASS.
- One guarded landing with `sup/land.sh` on khalidWorks (central host: main,
  governor, watchdog, Telegram): full qualification, generation switch under
  `ap3-landed`, then verified `ap3-sync` to Suknana (worker host only). 13 earlier
  generations stay for rollback.
- Owner's resume order: resume the pilot, start timers, `ap3-enable` on Suknana,
  and last `sup/unhold.sh` for #1726 (untouched until then).
- Start small: one slot, low-risk tasks, measure first-pass merge rate before
  widening.
- After resume, all fixes go through GitHub (main is the source of truth), no
  direct device edits.
- Owner decision 6: Baloot resumes here, before generalisation; generalisation
  runs on main in parallel without changing behaviour.

### Phase 2: generalise in place (no behaviour change)
Each item is one PR with a parity test showing Baloot behaviour is unchanged.
- Profile layer (`profiles/<name>.env`, started in #90) covers: target repo and
  branch, required check names, worker host and slot numbers, unit/timer names,
  state directory, labels, tracking issue numbers, owner-reserved paths and risk
  classes, model routing, reviewer settings, `merge_by` (`owner` or `pilot`) and
  `required_reviews` (0, 1 or 2 clean independent exact-head reviews), gate command list, generated-file list
  with regeneration commands, task sources, load limits, Telegram bot name (no
  token). The central-host identity (`BALOOT_HOST` or its equivalent) and the unit
  name prefix are explicit per project, with no default: a missing value is
  refused.
- ENG-merge (after ENG-ready) reads the owner-set `merge_by` and
  `required_reviews` profile pair. Main defaults to pilot-2. Every mode requires
  green hosted qualification including `pilot-gate`, decision-14 size and
  format caps, zero unresolved review threads, and merge-queue submission with
  `--match-head-commit`; never `--admin`. Only the owner changes the settings.
  The slice supersedes role-change decision C (“pilot never merges”) and the
  `MERGE_APPROVED` rule only after the owner separately lands ENG-merge on the
  live pilot through `sup/land.sh`; until then existing supervisor merge
  delegation remains and the pilot does not merge.
- PRs that touch `sup/prep` or `sup/baloot` regenerate closure.json,
  extraction.json and the wiring diff with the verifier; the 800-line limit does
  not count that generated output.
- Split engine tests from project tests (357 of 662 test files mention "baloot").
- Installer for a new project (today `install.sh` is 15 lines).
- Keep as Baloot modules: two-agent governance (agreement producer, plan_owner,
  ledger approvals), game-rule verifiers (rules_version, stateVersion, taqyeed,
  hidden information), BALOOT v3.12 trust pins, companion/conductor links.
- Classification agreed by both supervisors: #14/#15 (generations, landing, custody). Baloot supervisor:
  the generation and landing mechanism is engine-generic; Suknana sync and trust
  pins stay Baloot. Suknana agrees.

### Phase 3: port proven Aqar pieces
Proven in Aqar production (by its supervisor's logs):
- Draft-first CI: CI only after the PR is clean and holds the merge slot (38 CI
  runs for 36 merges in 24 h).
- Self-gate pass reuse when the head is unchanged (51 reuses in 24 h).
- Exact-head merge evidence (`AQAR-AUTOREVIEW PASS` on the exact head) and
  `--match-head-commit`. Aqar also merges with `--admin` (bypasses branch
  protection): not ported (owner decision 3).
- Escalation push to the supervisor session with Telegram fallback.
- Error registry (E01-E15) and the writer-facing gate summary.
- ci-feedback: a CI failure on a locally passed head becomes a gap in the local gate.

Ported with a redesign, not copied:
- Writer prompts live in files, not inside scripts.
- `prep.sh` is split into modules (Aqar's is 1167 lines and edited live; the engine
  runs an immutable snapshot per tick).
- Heavy-check queue: 2 normal slots plus 1 priority slot today; 547 min of total
  wait over 107 check starts so far on 2026-11-16 (about 5 min per start). Widen
  or tier it.
- Overlap guard "oldest first": a maximum-wait rule is a proposal still before
  the owner in Aqar (17 waits, 14 over two hours, an upper bound that includes
  busy-slot time, mostly from 2026-11-14).
- Cloud-review set: flips PASS to CHANGES after a main merge. Needs stability before
  porting.

### Phase 4: Aqar migrates (owner approves every step)
Preconditions from the Aqar supervisor:
1. Sync `aqar-autopilot-src` with the live directory, as the last step before the
   parity tests (live gate.sh changed again today).
2. Parity tests from Aqar logs. Existing: 12 replays and 7 scenarios (prep,
   gate-summary, receipt, self-gate, merge-gate). Missing: the full merge slot,
   governor, heavy, series-check, watchdog, autoreview, queue order.
3. Shadow run for several days on Aqar's PR flow, strictly read-only (no labels,
   comments or merges on Aqar PRs), comparing merge choice, task order, overlap
   guard, gate results and escalations.

### Phase 5: a third project
Installer plus profile; no engine code change expected.

## Cross-cutting rules
- Isolation (Suknana): the agent sandbox has no network and agent code never runs
  on the host outside the isolation wrapper. The Aqar supervisor reports Codex
  configured as `danger-full-access` inside the bwrap wrapper and has not measured
  network use. Aqar logs do not record agent network requests, so measuring needs
  a new tool (network log for writer runs, or a trial no-network run counting
  failures); then decide pre-fetch plus no-network.
  Owner decision 2: isolation is the engine default.
- CI budget: local pre-qualification first, one hosted run per final head, one at
  a time; draft-first once Phase 3 lands.
- P2 rule (owner decision 4), from the 2026-11-13 order: a non-blocking P2 is
  recorded as a follow-up and the PR merges; blocking means P0, P1, or a P2 that
  is security-related or dangerous (fail-open in a gate, verifier, monitoring or
  authority path; hidden information; data loss; stale-action acceptance) or of
  uncertain impact. The same order requires two reviews (an independent Claude
  reviewer and Codex) on the same head (owner decision 5). Aqar's reviewer rules
  also defer P2 after 3 or more rounds; that depends on how a "round" is counted
  (Aqar counts "fixing PR" lines, and rounds without a code change do not advance
  it usefully), so the engine counts a round only when the head changes.
- Each supervisor changes only its own scope; disagreements go to the owner.

## From plan to issues
After owner approval, each phase item becomes an issue on `baloot-pilot-tooling`
(one PR each, under 800 changed lines, self-contained text for the sandboxed
pilot), grouped under a tracker issue "Shared pilot engine".

## History
Draft PR #154 ("shared pilot plan v2, supervisor + Luna reconciled", opened 2026-11-17) was closed on
2026-12-02 by owner decision: this file is the approved plan and replaces it. #154 stays readable on
GitHub as the reference for the reconciliation discussion that led to this text.
