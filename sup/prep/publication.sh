commit_repair() { # A hook rejection must never reach the gate's destructive cleanup.
  local recovery rc
  git add -A || return 1
  git diff --cached --quiet && return 0
  if git commit -q -m "$1" > "$W/commit-failure.log" 2>&1; then return 0; else rc=$?; fi
  recovery=$(mktemp -d "$S/commit-rejected-${SLOT:-unknown}-XXXXXX") || {
    log "commit rejected rc=$rc; uncommitted repair retained in $PWD and $W/commit-failure.log"; return 1;
  }
  git diff --binary HEAD > "$recovery/work.patch"
  cp "$W/commit-failure.log" "$recovery/hook.log"
  [ ! -s "${PRIO_TAKEN:-${PRIO_FILE:-/nonexistent}}" ] || cp "${PRIO_TAKEN:-$PRIO_FILE}" "$recovery/packet.md"
  printf '%s\n' "$PWD" > "$recovery/worktree"
  log "commit rejected rc=$rc; repair and hook output retained in $recovery; no gate or push"
  return 1
}
prep_gate_and_fix() { # Retain the existing gate; reuse its pass only for its exact final inputs.
  local rc key final proof proof_mode
  setup_tree || return 1
  key=""
  if declare -F publication_gate > /dev/null; then
    key=$(publication_gate --key) || return 1
  fi
  gate_and_fix; rc=$?
  [ "$rc" = 0 ] || return "$rc"
  proof=$(sed -n '1p' "$W/publication-gate-pending" 2>/dev/null) || proof=
  proof_mode=$(sed -n '2p' "$W/publication-gate-pending" 2>/dev/null) || proof_mode=
  record_gate_pass || return 1
  final=changed
  if [ -n "$key" ]; then
    final=$(publication_gate --key) || return 1
  fi
  rm -f "$W/publication-gate-head" "$W/publication-gate-pending"
  if [ -n "$proof" ]; then
    if [ "$final" = "$proof" ]; then
      printf '%s\n' "$final" > "$W/publication-gate-head"
    fi
  elif [ "$final" = "$key" ]; then
    printf '%s\n' "$final" > "$W/publication-gate-head"
  fi
}
local_gate() { # Each real execution publishes only its unchanged final-input receipt.
  local before after executed rc mode author
  rm -f "$W/publication-gate-head" "$W/publication-gate-pending"
  before=$(publication_gate --key) || return 1
  LAST_GATE_MODE=
  GATE_LIGHT_AUTHOR=
  GH_NOCACHE=1 prep_local_gate
  rc=$?
  [ "$rc" = 0 ] || return "$rc"
  after=$(publication_gate --key) || return 1
  [ "$before" = "$after" ] && git diff --quiet && git diff --cached --quiet || return 1
  mode=${LAST_GATE_MODE:-full}
  author=
  if [ "$mode" = light ]; then
    author=${GATE_LIGHT_AUTHOR:-}
  fi
  executed=$(publication_gate --executed "$mode" "$author") || return 1
  if [ "$before" != "$executed" ]; then
    log "executed gate mode differs from the publication decision"
    return 1
  fi
  printf '%s\n%s\n' "$executed" "${LAST_GATE_MODE:-heavy}" > "$W/publication-gate-pending"
}
publication_gate() { # Verification belongs to the final clean HEAD, after any self-check repair.
  local head base key mode=full author= policy final proof proof_mode f cp=${pr:-${fixpr:-${adopt:-}}}
  if ! declare -F publication_gate_key > /dev/null; then
    publication_gate_key() {
      local mode=${1:-full} author=${2:-} head base task_code tools file policy cp=${pr:-${fixpr:-${adopt:-}}}
      head=$(git rev-parse HEAD) || return 1
      base=$(git rev-parse origin/main) || return 1
      if ! task_code=$(sed -n '/^TASK_CODE:/ {p;q;}' "$W/task.md" 2>/dev/null); then
        task_code=
      fi
      tools=${CODEX_TASKS_DEVTOOLS:-${PILOT_TEST_TOOLS_ROOT:-/home/khalid/work/codex-tasks}/devtools}
      policy=$({
        printf '%s\n' "$mode" "$author" "${BALOOT_HEAVY_LOCKS:-1}" "$cp" "${BALOOT_TASK:-}" "$task_code"
        for file in "$D/gate.sh" "$D/gate-summary.sh" "$D/sup/author_selfcheck.py" \
            "$tools"/*.py "$tools"/*.cjs; do
          if [ -e "$file" ]; then
            sha256sum "$file" || return 1
          else
            printf 'missing %s\n' "$file"
          fi
        done
      } | sha256sum) || return 1
      printf '%s %s %s %s\n' "$head" "$base" "$(cat "$W/setup-tree" 2>/dev/null)" "$policy"
    }
  fi
  if [ "${1:-}" = --executed ]; then
    mode=${2:-full}
    author=${3:-}
    publication_gate_key "$mode" "$author"
    return $?
  fi
  setup_tree || return 2
  git diff --quiet && git diff --cached --quiet || {
    log "publication refused: uncommitted repair retained; commit must succeed first"; return 1;
  }
  head=$(git rev-parse HEAD) && base=$(git rev-parse origin/main) || return 1
  if declare -F gate_light_authorized > /dev/null && GH_NOCACHE=1 gate_light_authorized "$cp"; then
    mode=light
    author=${GATE_LIGHT_AUTHOR:-}
  fi
  key=$(publication_gate_key "$mode" "$author") || return 1
  if [ "${1:-}" = --key ]; then
    printf '%s\n' "$key"
    return 0
  fi
  [ "$(cat "$W/publication-gate-head" 2>/dev/null)" != "$key" ] || return 0
  proof=$(sed -n '1p' "$W/publication-gate-pending" 2>/dev/null) || proof=
  proof_mode=$(sed -n '2p' "$W/publication-gate-pending" 2>/dev/null) || proof_mode=
  if [ -n "$proof" ] && [ "$proof" = "$key" ]; then
    LAST_GATE_MODE=$proof_mode
    record_gate_pass || return 1
    printf '%s\n' "$proof" > "$W/publication-gate-head"
    rm -f "$W/publication-gate-pending"
    return 0
  fi
  if ! local_gate; then
    git diff --binary origin/main > "$W/publication-gate-failed.patch"
    log "publication refused: final local gate failed; work and logs retained in $W"
    if gate_only_infra "$W/gate.log"; then return 2; fi
    return 1
  fi
  [ "$(git rev-parse HEAD)" = "$head" ] && git diff --quiet && git diff --cached --quiet || return 1
  proof=$(sed -n '1p' "$W/publication-gate-pending" 2>/dev/null) || proof=
  proof_mode=$(sed -n '2p' "$W/publication-gate-pending" 2>/dev/null) || proof_mode=
  final=$(publication_gate --key) || return 1
  if [ -n "$proof" ]; then
    if [ "$final" != "$proof" ]; then
      log "publication authority changed during the gate; no cached pass"
      return 1
    fi
  else
    if [ "$final" != "$key" ]; then
      log "publication authority changed during the gate; no cached pass"
      return 1
    fi
    proof=$key
    proof_mode=${LAST_GATE_MODE:-heavy}
  fi
  LAST_GATE_MODE=$proof_mode
  record_gate_pass || return 1
  printf '%s\n' "$proof" > "$W/publication-gate-head"
  rm -f "$W/publication-gate-pending"
}
published_head_matches() { # Full local == remote branch == fresh PR head before review/labels.
  claim_fence "${1:-${fixpr:-${adopt:-}}}" || return 1
  local pr=${1:-} branch head remote prhead
  branch=$(git branch --show-current) && [ -n "$branch" ] || return 1
  head=$(git rev-parse HEAD) || return 1
  remote=$(timeout 60 git ls-remote --exit-code origin "refs/heads/$branch") || return 1
  [ "${remote%%[[:space:]]*}" = "$head" ] || { log "publication moved on origin/$branch; no handoff"; return 1; }
  if [ -n "$pr" ]; then
    prhead=$(GH_NOCACHE=1 gh pr view "$pr" -R "$R" --json headRefOid --jq .headRefOid) || return 1
    [ "$prhead" = "$head" ] || { log "PR #$pr head differs from the verified local head; no handoff"; return 1; }
  fi
}

ensure_draft() {
  local pr=$1 draft
  draft=$(GH_NOCACHE=1 gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft) || return 1
  case "$draft" in
    true) return 0 ;;
    false) gh pr ready "$pr" -R "$R" --undo > /dev/null || return 1 ;;
    *) return 1 ;;
  esac
  [ "$(GH_NOCACHE=1 gh pr view "$pr" -R "$R" --json isDraft --jq .isDraft)" = true ]
}

gpush() {
  local draft_pr=${fixpr:-${adopt:-${newpr:-}}} _bp=${fixpr:-${adopt:-${newpr:-}}}
  claim_fence "${_review_pr:-${fixpr:-${adopt:-}}}" || return 1
  [ -z "$draft_pr" ] || ensure_draft "$draft_pr" || return 1
  if [ "${_author_selfcheck_passed:-0}" != 1 ]; then
    author_selfcheck "${fixpr:-${adopt:-${newpr:-}}}" --stage-only || return 1
  fi
  if [ -n "$_bp" ] && [ -e .autopilot/pr-body-update.md ]; then
    [ -s .autopilot/pr-body-update-head ] && [ "$(cat .autopilot/pr-body-update-head)" = "$(git rev-parse HEAD)" ] || {
      log "staged body head differs from current HEAD; no handoff"; return 1;
    }
  fi
  publication_gate || return 1
  local out rc i d
  # Lesson 129 (#1665: a gate-fix round pushed without the owner-approved line; lesson 128 only checked the fix.md path): EVERY push of a
  # PR head checks its baloot-state/required-<pr>.txt against the committed HEAD. Unmet -> no push (fail closed, logged, not network).
  local _rp=${fixpr:-${adopt:-${pr:-}}} _rl _rt _miss=""
  if [[ "$_rp" =~ ^[0-9]+$ ]] && [ -s "$S/required-$_rp.txt" ]; then
    while IFS=$'\t' read -r _rl _rt; do [ -n "$_rl" ] || continue
      git show "HEAD:$_rl" 2>/dev/null | grep -qF -- "$_rt" || _miss="$_miss | $_rl must contain: $_rt"; done < "$S/required-$_rp.txt"
    if [ -n "$_miss" ]; then
      echo "REQUIRED-UNMET (lesson 129):$_miss" >&2; log "PR #$_rp: push refused, supervisor/owner requirement unmet:$_miss"
      { echo "# Why PR #$_rp left the queue (supervisor requirement unmet, $(date -u +%FT%TZ))"; echo "The push was refused: these owner/supervisor requirements are not in the committed head:$_miss"; echo "Apply them exactly, then commit."; } > "$S/repair-notes-$_rp.md"
      return 3
    fi
  fi
  for i in 1 2 3 4 5 6; do
    claim_fence "${fixpr:-${adopt:-}}" || return 1
    out=$(lease_publish git push "$@" 2>&1); rc=$?
    [ "$rc" = 0 ] && {
      [ -n "$out" ] && printf '%s\n' "$out"
      published_head_matches "${fixpr:-${adopt:-${newpr:-}}}" || return 1
      if [ -n "$_bp" ] && [ -e .autopilot/pr-body-update.md ] && [ "${_review_defer_body:-0}" != 1 ]; then
        local _staged_head _fresh_head _fresh_body
        _staged_head=$(cat .autopilot/pr-body-update-head 2>/dev/null) || _staged_head=
        [ -n "$_staged_head" ] && [ "$_staged_head" = "$(git rev-parse HEAD)" ] || {
          log "staged body head differs from current HEAD; no handoff"; return 1;
        }
        _fresh_head=$(GH_NOCACHE=1 gh pr view "$_bp" -R "$R" --json headRefOid --jq .headRefOid) || return 1
        [ "$_fresh_head" = "$_staged_head" ] || { log "PR #$_bp head differs from the verified local head; no handoff"; return 1; }
        if ! cmp -s .autopilot/pr-body-current.md .autopilot/pr-body-update.md; then
          if ! { claim_fence "$_bp" && lease_publish gh pr edit "$_bp" -R "$R" --body-file .autopilot/pr-body-update.md > /dev/null; }; then
            log "body publication failed; staged body retained"; return 64 # Dedicated post-push body failure status; git push already succeeded.
          fi
        fi
        _fresh_head=$(GH_NOCACHE=1 gh pr view "$_bp" -R "$R" --json headRefOid --jq .headRefOid) || return 1
        [ "$_fresh_head" = "$_staged_head" ] || { log "PR #$_bp head differs from the verified local head; no handoff"; return 1; }
        GH_NOCACHE=1 gh pr view "$_bp" -R "$R" --json body --jq .body > .autopilot/pr-body-current.md.tmp || return 1
        mv .autopilot/pr-body-current.md.tmp .autopilot/pr-body-current.md || return 1
        rm -f .autopilot/pr-body-update.md .autopilot/pr-body-update-head || return 1
      fi
      if [ -n "${WRITER_RECOVERY:-}" ]; then
        writer_verification_release || return 1
        writer_verification_resolved published || return 1
      fi
      return 0
    }
    printf '%s' "$out" | grep -qE 'Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure' || break
    [ "$i" = 6 ] && break
    d=$(( 15 * (1 << (i - 1)) )); [ "$d" -gt 240 ] && d=240
    echo "$(date -u +%FT%TZ) [push] network error (attempt $i), retrying in ${d}s: $(printf '%s' "$out" | tr '\n' ' ' | head -c 160)" >> "${LOG:-/dev/null}"
    sleep "$d"
  done
  printf '%s\n' "$out"; return "$rc"
}
