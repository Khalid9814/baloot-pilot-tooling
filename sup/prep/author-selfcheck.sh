author_selfcheck_key() { # Exact code bytes plus every deterministic check input.
  local tree head base f
  tree=$(nochange_snapshot_tree) && head=$(git rev-parse HEAD) && base=$(git rev-parse origin/main) || return 1
  { printf '%s\n' "$tree" "$head" "$base"
    for f in "$@" .autopilot/supervisor-guidance.md "$W/setup-tree" \
        "$D/sup/author_selfcheck.py" "$D/sup/nochange_preflight.py" "$D/gate.sh" "$D/gate-summary.sh" \
        /home/khalid/work/codex-tasks/devtools/gate.py; do
      printf '%s\n' "$f"
      if [ -e "$f" ]; then sha256sum "$f" || return 1; else printf '%s\n' missing; fi
    done
  } | sha256sum | cut -d' ' -f1
}
author_selfcheck_once() {
  local packet=$1 body=$2 admission=$3 key final rc
  publication_gate; rc=$?; [ "$rc" = 0 ] || return "$rc"
  python3 "$D/sup/author_selfcheck.py" --assemble "$body" "$admission" \
    "$W/body-assembly.json" .autopilot/pr-body-current.md || return 1
  key=$(author_selfcheck_key "$packet" "$body" "$admission") || return 1
  [ "$(cat "$W/author-selfcheck-key" 2>/dev/null)" != "$key" ] || return 0
  timeout 900 python3 "$D/sup/author_selfcheck.py" "$PWD" "$packet" "$body" "$admission" .autopilot/supervisor-guidance.md; rc=$?
  case "$rc" in 0) ;; 124|137) return 2 ;; *) return 1 ;; esac
  # The existing gate already classifies pinned failures against the base, bounds
  # execution and observes the owner's heavy/light scheduling policy. Reuse its
  # exact-input result instead of running a second, stricter pinned-test batch.
  publication_gate; rc=$?; [ "$rc" = 0 ] || return "$rc"
  final=$(author_selfcheck_key "$packet" "$body" "$admission") || return 1
  [ "$final" = "$key" ] || return 1
  printf '%s\n' "$key" > "$W/author-selfcheck-key"
}

author_selfcheck() { # one repair opportunity per run, at every publication/review boundary
  local pr=${1:-} stage_only=0 t0=$SECONDS packet=.autopilot/task-packet.md body admission rc=1
  [ "${2:-}" != --stage-only ] || stage_only=1
  mkdir -p .autopilot
  if [ -n "$pr" ]; then
    [ -s .autopilot/pr-body-current.md ] || gh pr view "$pr" -R "$R" --json body --jq .body > .autopilot/pr-body-current.md
    body=.autopilot/pr-body-current.md
    [ ! -s .autopilot/pr-body-update.md ] || body=.autopilot/pr-body-update.md
    # Canonical assembly may add frozen admission even without a writer-authored
    # replacement. Publish those bytes through the same checked body channel.
    if [ "$body" = .autopilot/pr-body-current.md ]; then
      cp "$body" .autopilot/pr-body-update.md || return 1
      body=.autopilot/pr-body-update.md
    fi
    if [ ! -s "$packet" ]; then
      { echo 'EXPECTED_FILES:'; gh api "repos/$R/pulls/$pr/files?per_page=100" --paginate --jq '.[].filename' | sed 's/^/- /'; echo 'SAFETY_CHECK: same PR'; } > "$W/selfcheck-packet.md"
      packet="$W/selfcheck-packet.md"
    fi
  else
    body=.autopilot/pr-body.md
    [ -s "$packet" ] || packet="$W/task.md"
  fi
  [ ! -s "$W/author-packet.md" ] || packet="$W/author-packet.md"
  admission="$W/libadmit-A.md"
  [ ! -s "$W/libadmit-frozen.md" ] || admission="$W/libadmit-frozen.md"
  if author_selfcheck_once "$packet" "$body" "$admission" > "$W/selfcheck.log" 2>&1; then rc=0
  else
    rc=$?
    if [ "$rc" = 2 ]; then
      log "SELFCHECK infrastructure recovery; no writer or repair allowance consumed"
      if [ -n "$pr" ]; then
        gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing > /dev/null
      fi
      return 2
    fi
    if [ ! -e "$W/selfcheck-repair-used" ]; then
      touch "$W/selfcheck-repair-used"
      cp "$W/selfcheck.log" .autopilot/selfcheck-evidence.md
      printf '%s\n' 'Author self-check failed. Fix the root causes in .autopilot/selfcheck-evidence.md within this same round. Respect EXPECTED_FILES and the frozen LIBRARY_ADMISSION record, repeat its entries in the PR body. For an existing PR write the complete corrected body to .autopilot/pr-body-update.md; for new work use .autopilot/pr-body.md. Run focused failing tests. Do not push or dispatch review. This is the one self-check repair attempt.' > "$W/selfcheck-fix.md"
      ISOLATION_FLOW=prep-fix EFFORT=high codex_run "$W/repo" "$W/selfcheck-fix.md" "$W/selfcheck-fix.out"
      git add -A; git diff --cached --quiet || git commit -q -m 'fix: author self-check findings (autopilot)'
      [ -z "$pr" ] || { [ ! -s .autopilot/pr-body-update.md ] || body=.autopilot/pr-body-update.md; }
      if author_selfcheck_once "$packet" "$body" "$admission" > "$W/selfcheck.log" 2>&1; then
        if git diff --quiet && git diff --cached --quiet; then rc=0
        else echo 'Self-check repair is not committed on HEAD (commit rejected); no handover.' >> "$W/selfcheck.log"; fi
      else
        rc=$?
        if [ "$rc" = 2 ]; then
          log "SELFCHECK publication infrastructure failed after author repair; repair retained"
          return 2
        fi
      fi
    fi
  fi
  if [ "$rc" = 0 ]; then
    if [ -n "$pr" ] && [ "$stage_only" = 1 ]; then
      [ -s .autopilot/pr-body-update.md ] || cp "$body" .autopilot/pr-body-update.md || return 1
      git rev-parse HEAD > .autopilot/pr-body-update-head.tmp || return 1
      mv .autopilot/pr-body-update-head.tmp .autopilot/pr-body-update-head || return 1
    elif [ -n "$pr" ] && [ "$body" = .autopilot/pr-body-update.md ]; then
      claim_fence "$pr" && lease_publish gh pr edit "$pr" -R "$R" --body-file "$body" > /dev/null || rc=1
    fi
  fi
  if [ "$rc" = 0 ]; then log "SELFCHECK seconds=$((SECONDS - t0)) result=pass"; return 0; fi
  log "SELFCHECK seconds=$((SECONDS - t0)) result=fail"
  if [ -n "$pr" ]; then
    { echo "# Author self-check needs-fix PR #$pr"; cat "$W/selfcheck.log"; } > "$S/repair-notes-$pr.md"
    gh pr edit "$pr" -R "$R" --remove-label autopilot:preparing --remove-label autopilot:prepared --add-label autopilot:needs-fix > /dev/null
  else
    cp "$W/selfcheck.log" "$S/selfcheck-needs-fix-${SLOT:-new}.md"
    # Preserve the initial task and its patch, since no PR exists to carry needs-fix yet.
    git diff origin/main > "$S/selfcheck-needs-fix-${SLOT:-new}.patch"
    [ ! -s "${PRIO_TAKEN:-${PRIO_FILE:-/nonexistent}}" ] || cp "${PRIO_TAKEN:-$PRIO_FILE}" "$S/selfcheck-needs-fix-${SLOT:-new}-packet.md"
  fi
  return 1
}
# END nochange_partBC
