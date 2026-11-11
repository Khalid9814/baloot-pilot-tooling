# PRIORITY TASK — LR-141: extract the gateway durable-claim renewal out of game.gateway.ts (#780 chain, first P64 slice)
TASK_CODE: LR-141-RENEWAL-01
TASK_TITLE: LR-141: extract gateway durable claim renewal (behaviour-preserving)
Decision: owner priority order R46 (CI, then #780 chain, then rules v1.4, then design); packet #1527 c6575929541 (read it fully with gh api repos/Khalid9814/baloot-platform/issues/comments/6575929541 --jq .body and follow it exactly). Its blockers (#1290, #1504, #1558) are merged. The packet was measured at main 8cadab22: RE-MEASURE every count on fresh main and re-derive the caps with the same deltas (game.gateway.ts must shrink by >= 35 physical lines; registry files grew since: module.json 252->257, AGENTS.md 94->100 — keep the packet's +1/+2 deltas).
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/lr141-renewal-01
EXPECTED_FILES:
- apps/api/src/game/game.gateway.ts
- apps/api/src/game/gateway/durable-claim-renewal.ts
- apps/api/src/game/gateway/durable-claim-renewal.spec.ts
- apps/api/src/game/module.json
- apps/api/src/game/AGENTS.md
- scripts/file-size-budget.baseline.json (ONLY the apps/api/src/game/game.gateway.ts entry, lowered to the new line count; scope adjustment, lesson 181)
CONSTRAINTS (HIGH risk: server gameplay path): behaviour-identical move of startDurableGatewayClaimRenewal and its 5,000 ms constant; no change to claim semantics, timers (server time stays authoritative), stateVersion, hidden information or rules_version; reuse existing seams; no descriptor/handler rewiring (LR-155 is later). Each file <= 600 lines except the shrinking facade.
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit (.autopilot/LR-141-RENEWAL-01-libadmit.md).
SAFETY_CHECK: only EXPECTED_FILES; move identity reported honestly (mixed: moved code + new characterization spec); no test weakened.
VERIFICATION: the new focused spec (fake timers) + the existing gateway specs that cover claim renewal; npm run lint; architecture/registry verifiers for module.json/AGENTS.md; git diff --check origin/main. Exit codes in the PR body.
COMMIT MESSAGE: refactor(gateway): extract durable claim renewal (LR-141-RENEWAL-01)
PR: draft; title "refactor(LR-141-RENEWAL-01): extract gateway durable claim renewal".
MERGE POLICY: standing authorization via the merge gate; full HIGH review rules.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: internal module move; no setup/runtime command changes.
