repair_expected_files() { # PR files plus centrally verified owner scope; guidance prose grants no authority.
  local grant files
  grant=$(owner_grant scope "$1" "" "") || return 1
  files=$(gh api "repos/$R/pulls/$1/files?per_page=100" --paginate --jq '.[].filename') || return 1
  python3 - "$grant" "$files" <<'PYSCOPE'
import json, sys
grant = json.loads(sys.argv[1])
files = sys.argv[2].splitlines()
if not files: raise SystemExit('PR files unavailable')
print('EXPECTED_FILES: '+json.dumps(sorted(set(files) | set(grant['paths']))))
for path in sorted(grant['paths']):
    print('OWNER_SCOPE_GRANT: '+json.dumps(path)+' '+grant['evidence_url'])
PYSCOPE
}
squash_state() {
  local op=$1; shift
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    local quoted; printf -v quoted '%q ' "$@"
    $KW_SSH "python3 '${KW_S%/baloot-state}/sup/pending_squash.py' '$op' '$KW_S' '$fixpr' $quoted"
  else python3 "$D/sup/pending_squash.py" "$op" "$S" "$fixpr" "$@"; fi
}
resume_squash() {
  local pending="$S/pending-squash-$fixpr.json" old result branch digest observed
  [ -s "$pending" ] || return 1
  [ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["phase"])' "$pending")" = pending ] || return 1
  read -r old result branch digest < <(python3 -c 'import json,sys;r=json.load(open(sys.argv[1]));print(r["old_head"],r["result"],r["branch"],r["bundle"]["sha256"])' "$pending")
  printf '%s  %s\n' "$digest" "$S/pending-squash-$fixpr.bundle" | sha256sum -c --status || return 2
  observed=$(git ls-remote origin "refs/heads/$branch") || return 2
  observed=${observed%%[[:space:]]*}
  if [ "$observed" = "$result" ]; then squash_state complete "$result" "$CLAIM_GENERATION" >/dev/null || return 2; return 0; fi
  owner_grant squash "$fixpr" "$old" 1 >/dev/null || return 2
  [ "$branch" = "$br" ] || return 2
  [ "$observed" = "$old" ] || { log "pending squash remote lease changed; retained for owner recovery"; return 2; }
  git fetch -q "$S/pending-squash-$fixpr.bundle" refs/pilot/pending-squash && git reset -q --hard "$result" || return 2
  local_gate || return 2
  lease_publish git push --force-with-lease="$branch:$old" origin "$result:refs/heads/$branch" || return 2
  observed=$(git ls-remote origin "refs/heads/$branch") || return 2
  [ "${observed%%[[:space:]]*}" = "$result" ] || return 2
  squash_state complete "$result" "$CLAIM_GENERATION" >/dev/null || return 2
  return 0
}
