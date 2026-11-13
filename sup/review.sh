#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
A=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
source "$A/sup/patch-id.sh"
# Supervisor one-page review of a Baloot PR (supervisor 2026-10-30, token reduction).
# Usage: review.sh <pr>          -> all mechanical checks + what changed since the last reviewed head
#        review.sh <pr> --mark   -> record the current head/net-diff as supervisor-reviewed (approval bookkeeping)
set -u
pr=$1; mode=${2:-}
[[ "$pr" =~ ^[1-9][0-9]*$ ]] || { echo 'invalid PR number' >&2; exit 1; }
S=${REVIEW_STATE:-$A/baloot-state}; R=Khalid9814/baloot-platform; REPO=${REVIEW_REPO:-/home/khalid/work/baloot-platform}
REV=$S/sup-reviewed   # lines: <pr> <head> <net-patch-id>
cd "$REPO" || exit 1
git fetch -q origin main "+pull/$pr/head:refs/sup/pr$pr" 2>/dev/null || { echo "fetch failed for #$pr"; exit 1; }
head=$(git rev-parse "refs/sup/pr$pr") || exit 1
mb=$(git merge-base origin/main "$head") || exit 1
EXCL=(':!.autopilot' ':!docs/code-map' ':!contracts/package_file_manifest.json' ':!README.md' ':!docs/architecture/module-inventory.json' ':!app/__tests__/fixtures/theme-paint-inventory.json' ':!admin-web/src/tests/fixtures/theme-paint-inventory.json' ':!test/fixtures/feedback-role-inventory.json')
# The complete PR must be nonempty. Exclusions are for display only: a valid
# documentation/artifact-only PR still has exact-head review evidence.
pid=$(pilot_patch_id "$mb" "$head" -- .) || exit 1
if [ "$mode" = --check ]; then
  # Patch equality never establishes a review on a different head.
  rec=$(awk -v p="$pr" '$1==p{print $2}' "$REV" 2>/dev/null)
  [ -n "$rec" ] && [ "$rec" = "$head" ] && python3 "$A/sup/review-evidence.py" --state "$S" --pr "$pr" --head "$head" && exit 0
  exit 1
fi
if [ "$mode" = --mark ]; then
  reference=$(python3 "$A/sup/review-evidence.py" --state "$S" --pr "$pr" --head "$head" --reference) || exit 1
  (
    flock -x 9 || exit 1
    tmp=$(mktemp "$REV.tmp.XXXXXX") || exit 1
    trap 'rm -f -- "$tmp"' EXIT
    if [ -e "$REV" ]; then awk -v p="$pr" '$1!=p' "$REV" > "$tmp" || exit 1; fi
    row="$pr $head $pid $reference"
    printf '%s\n' "$row" >> "$tmp" || exit 1
    mv -- "$tmp" "$REV" || exit 1
    grep -Fxq -- "$row" "$REV" || exit 1
  ) 9>"$REV.lock" || { echo 'review registry publication failed' >&2; exit 1; }
  # The author may still be running. Keep the real review receipt and let the
  # merge producer retry once both independently published decisions exist.
  python3 "$A/sup/merge_author.py" --state "$S" --pr "$pr" --head "$head" || echo "#$pr merge assessment pending author/admission evidence" >&2
  echo "#$pr marked reviewed at ${head:0:8} (patch-id ${pid:0:12})"; exit 0
fi
title=$(gh pr view "$pr" -R "$R" --json title,labels --jq '.title+"  ["+([.labels[].name|sub("autopilot:";"")]|join(","))+"]"' 2>/dev/null)
echo "## #$pr ${head:0:8}  $title"
prev=$(awk -v p="$pr" '$1==p{print $2" "$3}' "$REV" 2>/dev/null)
if [ -n "$prev" ]; then
  ph=${prev% *}; ppid=${prev#* }
  if [ "$ppid" = "$pid" ]; then echo "SINCE LAST REVIEW (${ph:0:8}): SAME NET DIFF (only base moved) -> previously approved content"
  else
    git cat-file -e "$ph" 2>/dev/null || git fetch -q origin "$ph" 2>/dev/null
    pmb=$(git merge-base origin/main "$ph" 2>/dev/null)
    echo "SINCE LAST REVIEW (${ph:0:8}) net-diff changed in:"
    for f in $( { git diff --name-only "$pmb" "$ph" -- . "${EXCL[@]}"; git diff --name-only "$mb" "$head" -- . "${EXCL[@]}"; } | sort -u); do
      a=$(git diff "$pmb" "$ph" -- "$f" | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | md5sum); b=$(git diff "$mb" "$head" -- "$f" | grep -E '^[-+]' | grep -vE '^(\+\+\+|---)' | md5sum)
      [ "$a" != "$b" ] && echo "  $f"
    done | head -40
  fi
else echo "FIRST REVIEW"; fi
echo "NET DIFF: $(git diff --shortstat "$mb" "$head" -- . "${EXCL[@]}")"
git diff --stat=120 "$mb" "$head" -- . "${EXCL[@]}" ':!docs/roadmap' | sort -t'|' -k2 -rn | head -15 | sed 's/^/  /'
sens=$(git diff --name-only "$mb" "$head" | grep -E '^(prisma/|server/(middleware|auth)/|server/modules/payments/|server/modules/.*/(auth|permission)|admin-web/app/api/admin/proxy/|\.github/workflows/|eslint\.config|package\.json|.*lock\.json|\.gitattributes|docs/ops/SUPERVISOR_RULES)' | head -20)
[ -n "$sens" ] && { echo "SENSITIVE FILES (read these hunks):"; echo "$sens" | sed 's/^/  /'; }
d=$(mktemp -d); git worktree add -q --detach "$d" "$head" 2>/dev/null; ln -s "$REPO/node_modules" "$d/node_modules" 2>/dev/null
chk() { local name=$1; shift; local out; out=$( (cd "$d" && "$@") 2>&1 ); local rc=$?; if [ $rc = 0 ]; then echo "  OK   $name"; else echo "  FAIL $name"; echo "$out" | tail -6 | sed 's/^/       /'; fi; }
echo "CHECKS:"
[ -z "$(git diff --name-only "$mb" "$head" -- docs/audits)" ] && echo "  OK   docs/audits untouched" || echo "  FAIL docs/audits changed"
chk removed-tests python3 -B $A/removed-tests.py "$mb"
chk removed-refs  python3 -B $A/removed-refs.py "$mb"
chk proven-kept   python3 -B $A/proven-kept.py "$mb"
chk diff-hygiene  python3 -B $A/diff-hygiene.py "$mb"
chk pr-size       env PR_SIZE_BRANCH="$(gh pr view "$pr" -R "$R" --json headRefName --jq .headRefName 2>/dev/null)" python3 -B $A/pr-size.py "$mb"
[ -f "$d/scripts/generate_state_machine_proof_counts.py" ] && chk proof-counts python3 -S scripts/generate_state_machine_proof_counts.py --check
[ -f "$d/scripts/generate-functional-readiness-summary.mjs" ] && chk readiness-summary node scripts/generate-functional-readiness-summary.mjs --check
# This checker consumes an Aqar-specific contract. Absence on both sides is
# intentional in Baloot; an unreadable tree is still an observation failure.
prov_scope=$(python3 - "$mb" "$head" <<'PY_PROVENANCE'
import subprocess
import sys
contract = 'contracts/state_machine_test_bindings.json'
applicable = False
for ref in sys.argv[1:]:
    result = subprocess.run(['git', 'ls-tree', '--name-only', ref, '--', contract], capture_output=True, text=True)
    if result.returncode:sys.exit('provenance tree observation failed')
    applicable = applicable or bool(result.stdout.strip())
print('APPLICABLE' if applicable else 'NOT_APPLICABLE')
PY_PROVENANCE
); scope_rc=$?
if [ "$scope_rc" = 0 ] && [ "$prov_scope" = NOT_APPLICABLE ]; then
  echo "  NOT_APPLICABLE provchk: Aqar state-machine bindings contract absent in Baloot base and head"
elif [ "$scope_rc" = 0 ] && [ "$prov_scope" = APPLICABLE ]; then
  prov=$(python3 "$A/sup/provchk.py" "$pr" 2>&1); prov_rc=$?
  if [ "$prov_rc" = 0 ] && [[ "$prov" =~ ^$pr\ main\ [0-9]+\ pr\ [0-9]+\ lost\ ([0-9]+)$ ]]; then
    lost=${BASH_REMATCH[1]}
    [ "$lost" = 0 ] && echo "  OK   proven bindings kept (provchk)" || echo "  FAIL provchk lost=$lost"
  else
    echo "  FAIL provchk unavailable or invalid (rc=$prov_rc): ${prov:0:240}"
  fi
else
  echo "  FAIL provchk applicability unavailable or invalid (rc=$scope_rc): ${prov_scope:0:240}"
fi
git diff --check "$mb" "$head" > /dev/null 2>&1 && echo "  OK   whitespace" || echo "  FAIL whitespace (git diff --check)"
git -C "$REPO" worktree remove --force "$d" 2>/dev/null
last=$(gh api "repos/$R/issues/$pr/comments?per_page=100" --jq '[.[]|select(.body|test("VERDICT|pre-review"))]|last|.body' 2>/dev/null | grep -m1 -oE 'VERDICT: [A-Z]+|APPROVE|BLOCK')
echo "LAST CODEX VERDICT: ${last:-none}"
echo "NEXT: read sensitive hunks with git diff $mb ${head:0:8} -- <file>; approve with: review.sh $pr --mark"
