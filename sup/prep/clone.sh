[ -n "${W:-}" ] || W=$(mktemp -d "$D/baloot-runs/prep$SLOT.XXXX")
. "${PREP_SOURCE_ROOT:-$D}/sup/resource-lifetime.sh"
resource_lease "$W" owner || {
  [ "${EVIDENCE_RETIRED:-0}" != 1 ] || primary_evidence_collection_failed "cannot lease evidence collection run $W"
  exit 1
}
git() { python3 "$D/sup/preparation_stage.py" "$S" git 120 git "$@"; }
clone_once() {
  rm -rf "$W/repo" "$W/gitdir"
  if [ "$(cat "$S/isolation-mode" 2>/dev/null)" = enforce ]; then
    # Keep task metadata inside its readable working directory in enforce mode.
    python3 "$D/sup/preparation_stage.py" "$S" clone 180 bash -c '_gh_call "$@"' _ repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate > "$W/clone.log" 2>&1 && ln -s repo/.git "$W/gitdir"
  else
    python3 "$D/sup/preparation_stage.py" "$S" clone 180 bash -c '_gh_call "$@"' _ repo clone "$R" "$W/repo" -- -q --reference /home/khalid/work/baloot-platform --dissociate --separate-git-dir "$W/gitdir" > "$W/clone.log" 2>&1
  fi
}
# An environment failure (clone, npm ci) must not cost a fix round or consume guidance, and must not leave the
# PR labelled "preparing" (which would hide it from every slot): release it and let the next run retry.
bail() {
  if [ "${EVIDENCE_RETIRED:-0}" = 1 ]; then primary_evidence_collection_failed "$1"; exit 0; fi
  log "$1; releasing ${fixpr:+#$fixpr }${adopt:+#$adopt }for retry"; for p in $fixpr $adopt; do task_pr_publish "$p" gh pr edit "$p" -R "$R" --remove-label autopilot:preparing > /dev/null; done; exit 0;
}
for _dp in $fixpr $adopt; do ensure_draft "$_dp" || bail "cannot establish draft state for #$_dp"; done
clone_once || { sleep 15; clone_once; } || bail "clone failed: $(tail -2 "$W/clone.log" | tr '\n' ' ' | head -c 200)"
cd "$W/repo" || bail "cannot enter selected repository $W/repo"
mkdir -p .autopilot "$W/gitdir/info" && echo ".autopilot/" >> "$W/gitdir/info/exclude"
# SUPERVISOR.md declares S/JOURNAL.md; absence is explicit diagnostic context.
# Retain full raw bytes outside repo and bind every later render to this capture.
JOURNAL_CAPTURE=$(python3 "${PREP_SOURCE_ROOT:-$D}/sup/prep/journal.py" capture "$S" "$W" "${fixpr:-${adopt:-}}") || bail "supervisor journal capture failed"
git config user.name "Baloot Autopilot (Codex)"; git config user.email "200409231+Khalid9814@users.noreply.github.com"; git config core.hooksPath /home/khalid/work/baloot-autopilot3/hooks  # Codex trailers on every commit (supervisor 2026-11-07)
