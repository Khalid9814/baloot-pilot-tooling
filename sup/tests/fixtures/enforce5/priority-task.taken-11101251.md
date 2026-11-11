# PRIORITY TASK — WD2-L1: room join sheet all-state presentation (design wave 2)
TASK_CODE: WD2-L1
TASK_TITLE: WD2-L1: join sheet states (busy semantics, error, keyboard inset)
Decision: owner priority order R46 (design after #780 and v1.4; v1.4 needs a refresh first, so design proceeds); packet #1527 c6546946294 and the wave packet c6544542005 (read both with gh api). Its only stop was formatting-only drift in the GENERATED apps/mobile/lib/l10n/app_localizations.dart at base 69b987ef, which predates the l10n prerequisite #1542. Re-check on fresh main: if a Flutter run still regenerates that file, restore it to HEAD mechanically after each run (content-diff check: formatting only) and never commit it; if the drift is content (not formatting), STOP with NO_TASK.
ISSUE_NUMBER: 1527
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/wd2-l1
EXPECTED_FILES:
- apps/mobile/lib/lobby/ui/elabha_room_entry_sheet.dart
- apps/mobile/test/lobby/wd2_room_entry_test.dart
- apps/mobile/lib/lobby/AGENTS.md
- apps/mobile/lib/lobby/module.json
METHOD: red-first behavioural tests for the measured missing delta (localized live busy semantics currently suppressed by ExcludeSemantics), then the minimal presentation change. Keep existing input, duplicate-submit, safe-error and keyboard-inset guards; no controller/action rewrite. The client decides nothing authoritative (join result comes from the server).
LIBRARY-FIRST: record LIBRARY_ADMISSION per /home/khalid/work/baloot-autopilot3/rules/library-docs.md before the first edit.
SAFETY_CHECK: only EXPECTED_FILES; generated l10n not committed; no test weakened; Arabic RTL verifier still passes.
VERIFICATION: flutter test test/lobby (via the repo's wt.py/mobile wrapper); the Arabic RTL product verifier; flutter analyze on changed files; git diff --check origin/main.
COMMIT MESSAGE: feat(lobby): WD2-L1 join sheet state presentation
PR: draft; title "feat(WD2-L1): join sheet state presentation".
MERGE POLICY: standing authorization via the merge gate (LOW risk: mobile UI).
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
README_IMPACT: NONE. README_IMPACT_REASON: UI presentation only.
