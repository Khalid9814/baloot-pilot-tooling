W=$(mktemp -d "$D/baloot-runs/merge.XXXX")
. "${BALOOT_SOURCE_ROOT:-$D}/sup/resource-lifetime.sh"
resource_lease "$W" || exit 1
# Retry one transport failure, retain diagnostics and remove an empty clone.
clone_slot() {
  rm -rf "$W/repo" "$W/gitdir"
  if [ "$(cat "$S/isolation-mode" 2>/dev/null)" = enforce ]; then
    # Keep task metadata inside its readable working directory in enforce mode.
    gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate > "$W/clone.log" 2>&1 && ln -s repo/.git "$W/gitdir"
  else
    gh repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate --separate-git-dir "$W/gitdir" > "$W/clone.log" 2>&1
  fi
}
clone_slot || { sleep 15; clone_slot; } || { log "clone failed (after retry): $(grep -v '^$' "$W/clone.log" | tail -2 | tr '\n' ' ' | head -c 200)"; rm -rf "$W"; exit 0; }
cd "$W/repo" || exit 0
mkdir -p .autopilot "$W/gitdir/info" && echo ".autopilot/" >> "$W/gitdir/info/exclude"
git config user.name "Baloot Autopilot (Codex)"; git config user.email "200409231+Khalid9814@users.noreply.github.com"; git config core.hooksPath /home/khalid/work/baloot-autopilot3/hooks  # Codex trailers on every commit (supervisor 2026-11-07)
_checkout=$(python3 "$D/sup/merge_slot.py" checkout --pr "$next" --repo "$W/repo" --state "$S" 2>"$W/checkout.err") || { log "PR #$next checkout failed; candidate stays prepared: $(head -c 200 "$W/checkout.err")"; exit 0; }
read -r br _candidate_head <<< "$_checkout"
INTEGRATION_PR=$next
gh pr view "$next" -R "$R" --json title --jq .title > .autopilot/pr-title.txt
gh pr view "$next" -R "$R" --json body --jq .body > .autopilot/pr-body.md
bash "$D/nm-cache.sh" "$W/repo" root > "$W/npm-ci.log" 2>&1 || log "npm ci failed (continuing)"  # shared node_modules cache
bash "$D/nm-cache.sh" "$W/repo/apps/api" api >> "$W/npm-ci.log" 2>&1 || log "apps/api npm ci failed (continuing)"  # Baloot: verifier/tests need apps/api deps (zod)
python3 "$D/sup/publication_fence.py" "$S" "$next" "$_candidate_head" -- gh pr edit "$next" -R "$R" --remove-label autopilot:prepared > /dev/null
_typed_slot=$(slot_accounting slot-admit "$S" "$next" "$W" "$R" "$br" "$_candidate_head") || {
  log "PR #$next admission waits for typed slot/accounting reconciliation"; exit 0;
}
SLOT_GENERATION=$(printf '%s\n' "$_typed_slot" | jq -er '.generation') || exit 1
if ! git merge-base --is-ancestor origin/main HEAD; then
  if premerge_main; then
    # Lesson 90 (Aqar item 4): check the MERGED tree before pushing it (fast verifiers, ~1 s each), so a bad merge never costs a CI round.
    _qc_fail=""
    for _qc in verify:game-protocol verify:game-protocol-contract-index verify:policy-split verify:file-size-budget verify:ts-import-boundaries verify:dart-import-boundaries lint; do
      node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_qc" 2>/dev/null || continue
      timeout 300 npm run -s "$_qc" > "$W/qc-$_qc.log" 2>&1 || _qc_fail="$_qc_fail $_qc"
    done
    if [ -n "$_qc_fail" ]; then
      { echo "The slot merged origin/main into this PR and these fast checks failed on the MERGED tree:$_qc_fail. Merge main into the branch, fix them, and re-run them."; for _q in $_qc_fail; do echo; echo "## npm run $_q"; tail -40 "$W/qc-$_q.log"; done; } > "$W/conflict.txt"
      log "PR #$next merged tree fails quick checks:$_qc_fail; sent back before push"
      pr=$next; send_back checks "$W/conflict.txt" "$_candidate_head"; exit 0
    fi
    # Never continue with an unpublished local integration after a failed push.
    if pe=$(gpush "$next" -q origin "HEAD:$br" 2>&1); then
      log "PR #$next merged with main in the slot (generated files regenerated)"
    else
      pe=$(printf '%s' "$pe" | sed 's/\x1b\[[0-9;]*m//g')
      { echo "The slot merged origin/main into this PR locally, but pushing the merge failed (repository pre-push hook or rejection). Fix the cause; do not skip the hook."; echo; printf '%s\n' "$pe" | tail -60; } > "$W/conflict.txt"
      log "PR #$next push of the merge with main failed in the slot: $(printf '%s' "$pe" | tr '\n' ' ' | head -c 300)"
      pr=$next; send_back conflicts "$W/conflict.txt" "$_candidate_head"; exit 0
    fi
  else
    echo "$PREMERGE_CONFLICTS" > "$W/conflict.txt"; pr=$next; send_back conflicts "$W/conflict.txt" "$_candidate_head"; exit 0
  fi
fi
log "PR #$next takes the merge slot"; tg "▶️ PR #$next دخل دوره للدمج: $(head -1 .autopilot/pr-title.txt)"
