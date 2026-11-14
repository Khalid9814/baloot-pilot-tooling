bash "$D/sup/light-gate-sync.sh"  # lesson 110
# lesson 213: preapproved-github.sh DISABLED. Its rows cite #1527 GitHub comments, which are agent-posted (owner-evidence model: only a chat answer
# recorded in claude-ledger.md counts). It wrote owner-approved-github-1714 at 20:49Z with no chat approval. .github approvals go only through approve-github.sh with a ledger: link.
if [ -n "$(find "$S" -maxdepth 1 -name roadmap-body.stamp -mmin -30 2>/dev/null)" ] && [ ! "$(ls -t "$S" | grep -m1 -x 'merged-.*')" ]; then :; else python3 "$D/sup/roadmap-body.py" --write > /dev/null 2>&1 && touch "$S/roadmap-body.stamp"; fi
bash "$D/sup/stack-sync.sh"  # lesson 182: open PRs of stacked tasks join their overlap stack
# lesson 216: rebase-approval.sh DISABLED. Carrying an owner exact-diff .github approval to a new diff by agent check weakens owner-reserved
# authority (Codex v36 plan review P1-1). Any new head or diff needs a fresh OWNER chat line naming that head and diff sha256.
bash "$D/sup/state-check.sh"  # lesson 160: label/queue invariants, repaired or escalated every tick
# Lesson 119: while GitHub reports an outage no PR takes the merge slot (its CI could not run or be trusted); logged once per outage.
if _ghs=$(bash "$D/sup/gh-status.sh"); then
  [ -e "$S/gh-outage-logged" ] || { touch "$S/gh-outage-logged"; log "GitHub outage ($_ghs): merge slot waits; nothing is sent back for it"; }
  exit 0
fi
[ -e "$S/gh-outage-logged" ] && { rm -f "$S/gh-outage-logged"; log "GitHub outage over: merge slot resumes"; }
