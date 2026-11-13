# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Sourced by prep.sh. Brings origin/main into the checked-out PR branch before Codex runs.
# AGENTS.md §0 makes Codex stop when the branch lacks the latest main, so the merge must happen here.
# Conflicts limited to generated files are resolved by taking main's copy and regenerating with the repo tools.
GENERATED_RE='^(packages/game-protocol/generated/.*|apps/mobile/lib/protocol/game_protocol_contract\.g\.dart|contracts/package_file_manifest\.json|docs/architecture/module-inventory\.json|docs/code-map/.*|app/__tests__/fixtures/theme-paint-inventory\.json|admin-web/src/tests/fixtures/theme-paint-inventory\.json|test/fixtures/feedback-role-inventory\.json|docs/roadmap/SUMMARY\.md|docs/roadmap/UNFINISHED_WORK\.md|docs/roadmap/DB_ADMIN_WIRING\.(json|md)|contracts/api_surface\.openapi\.json)$'
# Supervisor 2026-11-05 (root fix, #1950 escalated: Codex refused to hand-merge docs/roadmap/SUMMARY.md + UNFINISHED_WORK.md, which the readiness
# summary generator writes, and DB_ADMIN_WIRING.* written by db-admin-wiring:generate): these are fully generated, take main's copy and regenerate.

# Supervisor 2026-10-29 (root fix): machine-proof counters conflict on every proof merge. When the repo has the
# count generator (#1748), number-only conflict blocks in these files are taken from our side and recomputed.
# Supervisor 2026-10-31 (root fix, #1791/#1699 sent back as "conflicts" right after each merge): the RM-1 functional-readiness report files are derived counters that regen_generated
# recomputes (table + summary generators), but number-only conflict blocks in them were treated as real conflicts. Same rule as the proof counters: number-only -> keep our side, regenerate.
COUNT_FILES='contracts/state_machine_test_bindings.json drafts/plan-100/PLAN-REMAINING-2026-10-28.json drafts/plan-100/PLAN-REMAINING-2026-10-28.md docs/roadmap/FUNCTIONAL_READINESS.md docs/roadmap/functional_readiness.json'
# Lesson 108 (Aqar transfer item 8): hand-maintained JSON files (module.json registries, file-size/typecheck baselines, CI execution
# plan, task lifecycle) conflict whenever two PRs add entries. Object-only JSON is merged by structure with resolve_json3.py (key by key;
# arrays remain real conflicts without schema-declared unordered semantics). Conflicting scalar keys stay for review. package.json / lockfiles / generated
# files are never auto-merged (dependency changes are governed; generated files are regenerated).
resolve_structured_conflicts() {
  local f d; d="$(dirname "${BASH_SOURCE[0]}")"
  for f in $(git diff --name-only --diff-filter=U); do
    printf '%s\n' "$f" | grep -qE "$GENERATED_RE" && continue
    case "$f" in
      package.json|*/package.json|package-lock.json|*/package-lock.json|*.lock|*/generated/*) continue ;;
      *.json)
        # No schema declares arbitrary JSON arrays unordered. Keep their
        # conflicts for review; the generic resolver treats arrays as sets.
        (
          set -o pipefail
          for stage in 1 2 3; do
            git show ":$stage:$f" | jq -e 'all(..; type != "array")' >/dev/null || exit 1
          done
        ) || continue
        python3 -B -S "$d/resolve_json3.py" "$f" 2>/dev/null | grep -q '^RESOLVED' && scope_path "$f" && git add "$f" && STRUCT_RESOLVED="$STRUCT_RESOLVED $f" ;;
    esac
  done
  return 0
}
STRUCT_RESOLVED=""
resolve_count_conflicts() {
  [ -f scripts/generate_state_machine_proof_counts.py ] || return 0
  local f
  for f in $(git diff --name-only --diff-filter=U); do
    case " $COUNT_FILES " in *" $f "*)
      python3 -B -S "$(dirname "${BASH_SOURCE[0]}")/resolve_counts.py" "$f" | grep -q '^RESOLVED' && scope_path "$f" && git add "$f" ;;
    esac
  done
}

# Supervisor 2026-10-30 (root fix, #1712): a failing generator used to surface only as "(regeneration failed)", so Codex looped on README/manifest
# counts for 12 rounds while the real error (route-bound assertions missing in an e2e test) was hidden. Keep the generator's own error.
REGEN_ERR=""
regen_run() { local out; out=$("$@" 2>&1) || { REGEN_ERR="$* :: $(printf '%s' "$out" | tail -8 | tr '\n' ' ' | cut -c1-700)"; return 1; }; }

scope_path() {
  python3 - "${INTEGRATION_SCOPE:-[]}" "$1" <<'SCOPE_PATH'
import json,sys
sys.exit(0 if sys.argv[2] in json.loads(sys.argv[1]) else 1)
SCOPE_PATH
}
scope_stage() {
  local scope=${INTEGRATION_SCOPE:-}
  if [ -z "$scope" ]; then
    # A clean no-op needs no new path authority.
    [ -z "$(git status --porcelain --untracked-files=all)" ] && return 0
    REGEN_ERR="authenticated packet scope unavailable"; return 1
  fi
  python3 "$(dirname "${BASH_SOURCE[0]}")/sup/integration_scope.py" stage "$PWD" "$scope" || { REGEN_ERR="generated output outside authenticated scope"; return 1; }
}
regen_generated() {
  scope_stage || return 1
  if [ -f scripts/generate_state_machine_proof_counts.py ]; then
    regen_run python3 -B -S scripts/generate_state_machine_proof_counts.py || return 1
    scope_stage || return 1
  fi
  # Supervisor 2026-10-30 (#1754): RM-1 functional-readiness counters are derived; regenerate instead of hand-merging (ESCALATE-1712 root cause).
  # Supervisor 2026-10-30 (#1712 CI): the RM-1 report regions (FUNCTIONAL_READINESS.md headline/tables) come from the table
  # generator, not the summary generator; a hand-merged headline failed functional-readiness-inventory.contract.test.ts.
  if [ -f scripts/generate-functional-readiness-table.mjs ]; then
    regen_run node scripts/generate-functional-readiness-table.mjs || return 1
    scope_stage || return 1
  fi
  # Supervisor 2026-11-06 (#1964 CI red in the merge slot: committed OpenAPI JSON != YAML): the JSON is generated from the YAML now.
  if [ -f scripts/generate-openapi-json.mjs ]; then
    regen_run node scripts/generate-openapi-json.mjs || return 1
    scope_stage || return 1
  fi
  if [ -f scripts/generate-functional-readiness-summary.mjs ]; then
    regen_run node scripts/generate-functional-readiness-summary.mjs --write || return 1
    scope_stage || return 1
  fi
  # Supervisor 2026-11-02 (root fix, #1853/#1855 CI red: docs/code-map/semantic-references.json stale after #1845 merged): the code map records line numbers of
  # the GENERATED Prisma client symbols. After merging main the working tree still held the client generated from the OLD schema (nm-cache generates once at
  # checkout), so regenerating the map here described the previous client while CI regenerates it fresh. Regenerate the client first.
  if [ -f package.json ] && grep -q '"db:generate"' package.json; then regen_run npm run -s db:generate || return 1; fi
  # Baloot port: run each Aqar generator only when this repo defines it (Baloot has no code-map/architecture:inventory scripts;
  # its tracked generated artifact is the game-protocol contract index, generated by generate:game-protocol).
  _has_script() { node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$1" 2>/dev/null; }
  _has_script code-map && { regen_run npm run -s code-map || return 1; }
  _has_script architecture:inventory && { regen_run npm run -s architecture:inventory || return 1; }
  _has_script generate:game-protocol && { regen_run npm run -s generate:game-protocol || return 1; scope_stage || return 1; }
  # Supervisor 2026-11-05 (root fix, #1933 CI red "docs/roadmap/DB_ADMIN_WIRING.json is stale" after the slot merged main; #1937 mobile-shell-audit guard):
  # every derived artifact with a "<name>:generate" script AND a "<name>:check" script in package.json is regenerated here, so a NEW generator
  # added by any PR is covered without editing this list again (db:generate is handled above).
  if [ -f package.json ]; then
    for _gen in $(node -e 'const s=require("./package.json").scripts||{};for(const k of Object.keys(s)){const m=k.match(/^(.+):generate$/);if(m&&m[1]!=="db"&&s[m[1]+":check"])console.log(k)}' 2>/dev/null); do
      regen_run npm run -s "$_gen" || return 1
    done
    # Lesson 90: Baloot names them generate:<n> / verify:<n>. Regenerate each tracked one (code-map stays ignored by policy; game-protocol done above).
    for _gen in $(node -e 'const s=require("./package.json").scripts||{};for(const k of Object.keys(s)){const m=k.match(/^generate:(.+)$/);if(m&&s["verify:"+m[1]]&&m[1]!=="code-map"&&m[1]!=="game-protocol")console.log(k)}' 2>/dev/null); do
      regen_run npm run -s "$_gen" || return 1
    done
    scope_stage || return 1
  fi
  # Supervisor 2026-10-29 (root fix): the A1-49 theme paint inventories are derived from source (#1739, #1743 failed CI on a
  # stale fixture after moving screens). Regenerate them with the repo scripts like the other generated files.
  [ -f scripts/expo-theme-inventory.mjs ] && { node scripts/expo-theme-inventory.mjs --write > /dev/null 2>&1 || return 1; }
  [ -f scripts/admin-theme-inventory.mjs ] && { node scripts/admin-theme-inventory.mjs --write > /dev/null 2>&1 || return 1; }
  # Supervisor 2026-10-30: the feedback role inventory is derived too (#1750 moved a file and had to update it by hand).
  [ -f scripts/feedback-role-inventory.mjs ] && { node scripts/feedback-role-inventory.mjs --write > /dev/null 2>&1 || return 1; }
  scope_stage || return 1
  # The manifest hashes README and README counts the manifest's files: iterate until both are stable.
  for _ in 1 2 3; do
    [ -f scripts/generate_package_file_manifest.py ] && { regen_run python3 -B -S scripts/generate_package_file_manifest.py || return 1; }
    [ -f scripts/readme_package_counts.py ] && { regen_run python3 -B -S scripts/readme_package_counts.py || return 1; }
    scope_stage || return 1
  done
  # Validators reject leftover bytecode, so leave no __pycache__ behind.
  find . -name __pycache__ -type d -not -path './node_modules/*' -prune -exec rm -rf {} +
}

# Supervisor 2026-10-30 (root fix): PR #1756 committed .autopilot/pr-body.md and pr-title.txt to main, so every autopilot PR rewrote the
# same tracked files and every open PR conflicted with every merge ("real conflicts with main" / "merge commit failed"). These are local
# harness metadata and must never ride in a PR: drop them from the index (the working files stay) wherever a PR is merged with main.
drop_autopilot_meta() {
  local f
  for f in $(git diff --name-only --diff-filter=U | grep -E '^\.autopilot/'); do git rm -q --cached -f -- "$f" > /dev/null 2>&1; done
  [ -n "$(git ls-files .autopilot)" ] && git rm -r -q --cached .autopilot > /dev/null 2>&1
  return 0
}

_premerge_main_inner() { # 0 = HEAD contains origin/main and the tree is clean; 1 = real conflicts (merge aborted, files in $PREMERGE_CONFLICTS)
  PREMERGE_CONFLICTS=""
  git merge-base --is-ancestor origin/main HEAD && return 0
  if [ -z "${INTEGRATION_SCOPE:-}" ]; then
    INTEGRATION_SCOPE=$(python3 "$(dirname "${BASH_SOURCE[0]}")/sup/integration_scope.py" load "$S" "$PWD" "${INTEGRATION_PR:-${fixpr:-${adopt:-}}}") || { PREMERGE_CONFLICTS="(authenticated integration scope unavailable)"; return 1; }
  fi
  if ! git merge -q --no-commit --no-ff --no-verify origin/main > /dev/null 2>&1; then
    resolve_count_conflicts
    resolve_structured_conflicts
    PREMERGE_CONFLICTS=$(git diff --name-only --diff-filter=U | grep -vE "$GENERATED_RE" | grep -vE '^\.autopilot/')
    if [ -n "$PREMERGE_CONFLICTS" ]; then git merge --abort; return 1; fi
    drop_autopilot_meta   # only after the real-conflict verdict: dropping before an abort leaves the tree dirty
    git diff --name-only --diff-filter=U | xargs -r git checkout --theirs --
    regen_generated || { git merge --abort; PREMERGE_CONFLICTS="(regeneration failed: ${REGEN_ERR:-unknown})"; return 1; }
    git commit -q --no-edit || { git merge --abort; PREMERGE_CONFLICTS="(merge commit failed)"; return 1; }
    # Conflict recovery already regenerated and committed the final tree.
    [ -z "$(git status --porcelain)" ]; return $?
  fi
  drop_autopilot_meta
  regen_generated || return 1
  if [ -e "$(git rev-parse --git-dir)/MERGE_HEAD" ]; then git commit -q --no-edit || return 1; fi
  git diff --cached --quiet || git commit -q -m "chore: regenerate generated artifacts after merging main (autopilot)" || return 1
  [ -z "$(git status --porcelain)" ]
}

_premerge_park_inner() { # real conflicts: leave a LOCAL merge commit (PR head + origin/main) still holding the conflict markers,
  # so the tree is clean and contains main (AGENTS.md section 0) while Codex resolves them. Never pushed as is.
  PARK_BASE=$(git rev-parse HEAD)
  git merge -q --no-commit --no-ff --no-verify origin/main > /dev/null 2>&1
  drop_autopilot_meta
  resolve_count_conflicts
  resolve_structured_conflicts
  git diff --name-only --diff-filter=U | grep -E "$GENERATED_RE" | xargs -r git checkout --theirs --
  PARK_FILES=$(git diff --name-only --diff-filter=U)
  scope_stage || return 1; git commit -q --no-verify -m "autopilot local conflict parking (never pushed)"
}

unpark() { # br: after Codex resolved the markers, record the result as a proper merge commit of PR head + origin/main
  local br=$1 f left=""
  scope_stage || return 1; git diff --cached --quiet || git commit -q --no-verify -m "autopilot local resolution (folded below)"
  for f in $PARK_FILES; do
    [ -e "$f" ] && grep -qE '^(<<<<<<<|=======|>>>>>>>|\|\|\|\|\|\|\|)( |$)' "$f" && left="$left $f"
  done
  [ -n "$left" ] && { PREMERGE_CONFLICTS="markers left in:$left"; return 1; }
  # commit-tree bypasses both commit hooks; construct and validate the mandated
  # final paragraph before moving HEAD to the publishable merge.
  local trailers=$'Co-Authored-By: Codex <noreply@openai.com>\nAuthored-by-agent: Codex' merged message
  merged=$(git commit-tree "HEAD^{tree}" -p "$PARK_BASE" -p origin/main \
    -m "Merge origin/main into $br (conflicts resolved by the Codex autopilot)" -m "$trailers") || return 1
  message=$(git show -s --format=%B "$merged") || return 1
  [[ "$message" == *$'\n\n'"$trailers" ]] || { PREMERGE_CONFLICTS="(merge trailers invalid)"; return 1; }
  git reset -q --hard "$merged" || return 1
  drop_autopilot_meta
  regen_generated || return 1
  if [ -e "$(git rev-parse --git-dir)/MERGE_HEAD" ]; then git commit -q --no-edit || return 1; fi
  git diff --cached --quiet || git commit -q -m "chore: regenerate generated artifacts after merging main (autopilot)" || return 1
  [ -z "$(git status --porcelain)" ]
}

# Supervisor 2026-10-30 (root fix, found by a slot-faithful test): the harness overwrites the TRACKED .autopilot/pr-title.txt and pr-body.md before
# merging main, and git refuses to merge over locally modified tracked files ("merge commit failed", main not merged). Save the harness copies,
# put the tracked ones back to HEAD, run the merge logic, then put the harness copies back (they are untracked afterwards).
META_SAVE=""
_meta_save() {
  META_SAVE=$(mktemp -d)
  [ -d .autopilot ] && cp -a .autopilot/. "$META_SAVE/" 2> /dev/null
  [ -n "$(git ls-files .autopilot)" ] && git checkout -q -- .autopilot 2> /dev/null
  return 0
}
_meta_restore() {
  [ -n "$META_SAVE" ] && [ -d "$META_SAVE" ] && { mkdir -p .autopilot; cp -a "$META_SAVE/." .autopilot/ 2> /dev/null; rm -rf "$META_SAVE"; }
  META_SAVE=""
  return 0
}
# Supervisor 2026-10-31 (root cause of the #1788/#1782 slot push failures): node_modules is installed BEFORE main is merged in; when the merge brings a new
# dependency (libphonenumber-js via #1780) the pre-push/pre-commit typecheck fails on the stale install. Re-sync node_modules when the merge changed the lockfile.
premerge_main() { local rc l0 l1; l0=$(sha256sum package-lock.json 2>/dev/null); _meta_save; _premerge_main_inner; rc=$?; _meta_restore
  if [ $rc -eq 0 ]; then l1=$(sha256sum package-lock.json 2>/dev/null); [ "$l0" != "$l1" ] && [ -n "${D:-}" ] && { bash "$D/nm-cache.sh" "$PWD" root > /dev/null 2>&1 || true; }; fi
  return $rc; }
premerge_park() { local rc; _meta_save; _premerge_park_inner; rc=$?; _meta_restore; return $rc; }
