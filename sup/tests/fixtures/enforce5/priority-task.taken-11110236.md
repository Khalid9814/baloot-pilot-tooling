# PRIORITY TASK — Fix the red iOS release build on main: Crashlytics needs iOS 15.0, the Runner target is 13.0
ISSUE_NUMBER: 1527
TASK_CODE: MOBILE-IOS-MIN-15
TASK_TITLE: Raise the iOS deployment target to 15.0 so the no-codesign release build passes
BASE_BRANCH: main (fresh). WORK_BRANCH: codex/mobile-ios-min-15
EVIDENCE: scheduled "Mobile Release Candidate CI" job "Mobile RC iOS No-Codesign Build" on main 83c78982 (run 42945502409, job 130277197395) fails at `flutter build ios --release --no-codesign`: "Target Integrity (Xcode): The package product 'firebase-crashlytics' requires minimum platform version 15.0 for the iOS platform, but this target supports 13.0". apps/mobile/ios/Runner.xcodeproj/project.pbxproj has IPHONEOS_DEPLOYMENT_TARGET = 13.0 at lines 382, 509, 560. The previous scheduled run (fbef21e) was also red. The Crashlytics dependency came with #1275 and its resolved version is pinned by the committed pubspec.lock (#1678).
GOAL (root fix): raise the iOS minimum to 15.0 consistently everywhere it is declared for the app (all three build configurations in project.pbxproj, plus any Podfile `platform :ios`, AppFrameworkInfo.plist MinimumOSVersion, or SPM settings that declare it), so the deployment target matches the minimum the pinned dependencies require. Do NOT downgrade or remove Crashlytics, and do not edit pubspec.lock.
EXPECTED_FILES: apps/mobile/ios/Runner.xcodeproj/project.pbxproj (the three IPHONEOS_DEPLOYMENT_TARGET lines); README.md (one line stating the supported minimum: iOS 15.0). The dry run confirmed there is no Podfile and AppFrameworkInfo.plist declares no MinimumOSVersion.
SAFETY_CHECK: only EXPECTED_FILES; no .github change (dispatch only); no dependency or lockfile change; no Dart code change.
VERIFICATION: git diff --check origin/main; grep proves no 13.0 deployment target remains for the app; the iOS job does not run on pull requests (scheduled hosted macOS job), so after pushing, dispatch it on the work branch WITHOUT any workflow change: `gh workflow run mobile-release-candidate-ci.yml -R Khalid9814/baloot-platform --ref codex/mobile-ios-min-15`, and cite that run's 'Mobile RC iOS No-Codesign Build' job result for the exact head in the PR body.
README_IMPACT: UPDATE_REQUIRED. README_IMPACT_REASON: the supported minimum iOS version is a supported-surface fact (README freshness gate).
MERGE POLICY: standing authorization via the merge gate; full review rules.
FIX-ROUND LIMIT: 5 rounds, then split (owner, lesson 132).
NOTE FOR THE OWNER REPORT: iOS 15.0 becomes the minimum supported iOS version (iPhone 6s and newer).
COMMIT MESSAGE: fix(mobile): raise iOS deployment target to 15.0 for Crashlytics (MOBILE-IOS-MIN-15)
PR: draft; title "fix(MOBILE-IOS-MIN-15): iOS deployment target 15.0".
