# PRIORITY TASK — Mobile RC iOS nightly: golden images are compared on the wrong platform
TASK_CODE: MOBILE-RC-IOS-GOLDENS-1
TASK_TITLE: Run golden-image comparisons only on their reference platform in the Mobile RC iOS lane
ISSUE_NUMBER: 1527
Decision: AGENTS.md Root-Cause Fixes. Evidence (supervisor 2026-11-10): "Mobile Release Candidate CI" scheduled job "Mobile RC iOS No-Codesign Build"
  has failed EVERY night since 2026-11-05 (runs 41954914305, 42150003215, 42328896399, 42438380805, 42550760595, 42742414307). Failures are only
  golden tests (apps/mobile/test/game/ui/mobile_table_golden_test.dart, mobile_result_golden_test.dart): "Pixel test failed, 0.84%, 11050px diff" on the
  macOS runner — golden PNGs are produced on the Linux reference platform; font/AA rasterization differs on macOS. All non-golden tests pass there.
BASE_BRANCH: main (fresh)
WORK_BRANCH: codex/impl-mobile-rc-ios-goldens-1
REQUIRED PROPERTY: golden comparisons still run, with zero tolerance change, on the platform that generated the reference images (find which CI
  job runs them on Linux and prove it in the PR body); the iOS lane keeps building and running every non-golden test; no golden is regenerated or
  loosened; no test is skipped by condition inside the test files. Prefer the Flutter-native mechanism (test tags, e.g. a "golden" tag declared in
  apps/mobile/dart_test.yaml and --exclude-tags in the iOS job) — record LIBRARY_ADMISSION/LIBRARY_DOCS (flutter_test / package:test tags) before editing.
  If NO Linux job currently runs the goldens, stop with NO_TASK and say so (then the fix is to add them to a Linux lane — owner .github decision).
EXPECTED_FILES: the Mobile RC workflow file under .github/workflows/ that defines the iOS no-codesign job (only its flutter test invocation),
  apps/mobile/dart_test.yaml (tag declaration; NEW if absent), the two golden test files (only to add the tag annotation), and any existing test
  that pins that workflow's commands (git grep the workflow name in scripts/).
OWNER-RESERVED: the .github diff needs the owner's approval (merge-gated; not pre-approved).
SAFETY_CHECK: only EXPECTED_FILES; no golden image changed; no tolerance added; no test weakened or removed.
VERIFICATION: flutter test --tags golden on Linux passes; flutter test --exclude-tags golden passes; workflow pinning tests pass; git diff --check origin/main.
README_IMPACT: NONE. README_IMPACT_REASON: CI test selection only.
MERGE POLICY: standing authorization via the merge gate + owner approval of the exact .github diff.
FIX-ROUND LIMIT: 5 rounds then split (owner, lesson 132).
COMMIT MESSAGE: ci(mobile): compare golden images only on their reference platform (MOBILE-RC-IOS-GOLDENS-1)
PR: draft; title "ci(MOBILE-RC-IOS-GOLDENS-1): golden comparisons only on the reference platform".
