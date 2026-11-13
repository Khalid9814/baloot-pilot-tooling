#!/bin/bash
# Regression tests for guidance-check.py using my three real guidance mistakes of 2026-11-09 (must block) and fixed versions (must pass).
A=$(readlink -f "${PILOT_TREE:-$(dirname "$(dirname "$(readlink -f "$0")")")}")
C="$A/sup/guidance-check.py"
T=$(mktemp -d); trap 'rm -rf $T' EXIT
S=$T/state; mkdir -p $S; touch $S/github-ci-only-901        # PR 901 = CI-exception PR, no .github approval
pass=0; fail=0
expect() { # expect <0|1> <name> <pr> <text>
  printf '%s\n' "$4" > $T/g.md
  python3 - "$3" $T/g.md $S "$C" <<'PY' >/dev/null; rc=$?
import sys, importlib.util
spec = importlib.util.spec_from_file_location("gc", sys.argv[4]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from pathlib import Path
sys.exit(1 if m.check(sys.argv[1], Path(sys.argv[2]).read_text(), Path(sys.argv[3])) else 0)
PY
  if [ "$rc" = "$1" ]; then pass=$((pass+1)); echo "PASS $2"; else fail=$((fail+1)); echo "FAIL $2 (rc=$rc want $1)"; fi
}
# mistake 1 (#1686 06:20Z): heavy local evidence on a github-ci-only PR
expect 1 "G1 blocks heavy local evidence" 901 "- Prove it: run that npm script (npm run test:verifier-targets) locally and record command + exit code"
expect 0 "G1 allows GitHub CI evidence"  901 "- full test:verifier-targets evidence = the GitHub CI job on the pushed head"
expect 0 "G1 ignores non-exception PR"   902 "- run npm run test:verifier-targets locally and record the exit code"
# mistake 2 (#1685 06:45Z): no-change guidance without expiry
expect 1 "G2 blocks no-change without expiry" 902 "This round: make NO file change. Update the body only."
expect 0 "G2 allows no-change with expiry"    902 "This round: make NO file change. This instruction ends if a new review finding appears."
# mistake 3 (pilot rule behind #1685): contract claim without citation
expect 1 "G3 blocks uncited contract"  902 "Any workflow change must update scripts/ci-execution-plan.json, required by the CI contract."
expect 0 "G3 allows cited contract"    902 "required by scripts/ci-execution-plan.test.mjs:486 (fixed suite set)"
# scope hygiene
expect 1 "G4 blocks .github without approval" 901 "Add to EXPECTED_FILES:
- .github/workflows/ci-ready.yml"
expect 1 "G4 blocks glob scope" 902 "Add to EXPECTED_FILES:
- scripts/ci/*"
expect 0 "G4 allows exact file" 902 "Add to EXPECTED_FILES:
- scripts/verify-mobile-four-player-e2e-release-candidate.mjs"
echo "RESULT pass=$pass fail=$fail"; [ $fail = 0 ]
