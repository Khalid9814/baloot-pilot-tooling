# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Sourced by prep.sh. Lesson 204 (owner 2026-11-10 «طبقه»: 8 merges in 107 fix rounds; the review layers ran one after another,
# pre-review -> prepared -> Codex bot -> cloud auto-review, each finding a new issue in its own round). ONE REVIEW BATCH PER HEAD:
#  * rb_start   (pre-review start): marker review-batch-<pr>-<head> in khalidWorks' state dir, so the cloud auto-review takes the
#                head although it is not labelled prepared yet, and the Codex bot review is requested on the same head now.
#  * rb_block   (pre-review BLOCK): its output (+ the C21b Luna review) is stored with the batch and batchwait-<pr> is written.
#  * rb_waiting (fix candidate loop): a blocked PR is not fixed until the cloud auto-review AND the Codex bot have reported on that
#                exact head, or RB_TIMEOUT (40 min) passed since the block, or its head moved.
#  * rb_combine (right after the claim): ONE evidence-<pr>.md with a section per reviewer; the fix round fixes ALL of it at once.
# khalidWorks holds the batch files (the cloud reviewer runs there); sknana reads/writes them over KW_SSH like claim_pr/mirror_esc.
# Timing only: every gate (exact-head PASS at merge, thread resolution, C21b, lesson 74, the split rule) is unchanged.
RB_TIMEOUT=${RB_TIMEOUT:-2400}
RB_HEAD=""; RB_LUNA=""
_rb_ok() { [[ "$1" =~ ^[A-Za-z0-9._-]+$ ]]; }
rb_put() { # name < content: atomic write into khalidWorks' state dir
  _rb_ok "$1" || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "cat > $KW_S/.$1.$$ && mv -f $KW_S/.$1.$$ $KW_S/$1"
  else cat > "$S/.$1.$$" && mv -f "$S/.$1.$$" "$S/$1"; fi
}
rb_cat() { _rb_ok "$1" || return 1; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "cat $KW_S/$1" 2>/dev/null; else cat "$S/$1" 2>/dev/null; fi; }
rb_has() { _rb_ok "$1" || return 1; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "test -e $KW_S/$1" 2>/dev/null; else [ -e "$S/$1" ]; fi; }
rb_rm()  { _rb_ok "$1" || return 1; if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then $KW_SSH "rm -f $KW_S/$1" 2>/dev/null; else rm -f "$S/$1"; fi; }
rb_cloud_on() { # the cloud auto-reviewer is live (MODE cloud, no PAUSE) on khalidWorks
  local m
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then m=$($KW_SSH "cat $D/autoreview/MODE; test -e $D/autoreview/PAUSE && echo PAUSE" 2>/dev/null)
  else m=$(cat "$D/autoreview/MODE" 2>/dev/null; [ -e "$D/autoreview/PAUSE" ] && echo PAUSE); fi
  [ "$m" = cloud ]
}
rb_cloud_body() { # pr head -> body of the newest comment with an exact cloud VERDICT line for this head (same rule as the cloud script)
  GH_NOCACHE=1 gh api --paginate --slurp "repos/$R/issues/$1/comments?per_page=100" 2>/dev/null | jq -r --arg h "$2" \
    '[.[][] | select(.body | test("(?m)^Claude review (PASS|CHANGES REQUESTED) at head " + $h + "\\b"))] | last | .body // empty' 2>/dev/null
}
rb_bot() { ( . "$D/mergegate.sh" > /dev/null 2>&1; GH_NOCACHE=1 bot_state "$1" "$2" ); }  # clean | findings | none (merge-gate rule)
rb_start() { # pr head: open the batch on the published head the pre-review is about to judge
  local pr=$1 h=$2 cur
  [[ "$pr" =~ ^[0-9]+$ ]] && [[ "$h" =~ ^[0-9a-f]{40}$ ]] || return 0
  cur=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$pr" --jq .head.sha 2>/dev/null)
  [ "$cur" = "$h" ] || { log "PR #$pr review batch not opened: ${h:0:8} is not the published head (${cur:0:8})"; return 0; }
  RB_HEAD=$h
  rb_has "review-batch-$pr-$h" || { date +%s | rb_put "review-batch-$pr-$h" || { log "PR #$pr review batch marker could not be written on khalidWorks; cloud review waits for prepared as before"; }; }
  if [ ! -e "$S/botreq-$h" ] && ! rb_has "botreq-$h" && [ "$(rb_bot "$pr" "$h")" = none ]; then
    gh pr comment "$pr" -R "$R" --body "@codex review" > /dev/null && { touch "$S/botreq-$h"; : | rb_put "botreq-$h"; }
  fi
  log "PR #$pr review batch opened on ${h:0:8}: pre-review, cloud auto-review and Codex bot review run on this same head (lesson 204)"
}
rb_block() { # pr review-out: the pre-review blocked RB_HEAD -> store its findings with the batch and hold the fix round
  local pr=$1 h=$RB_HEAD
  [ -n "$h" ] || return 0
  rb_put "review-batch-$pr-$h.pre" < "$2"
  if [ -n "$RB_LUNA" ] && [ -s "$RB_LUNA" ]; then rb_put "review-batch-$pr-$h.luna" < "$RB_LUNA"; fi
  echo "$h $(date +%s)" | rb_put "batchwait-$pr" && log "PR #$pr pre-review BLOCK on ${h:0:8}: the fix round waits for the cloud auto-review and the Codex bot on this head (max $((RB_TIMEOUT / 60)) min, lesson 204)"
}
rb_waiting() { # pr -> 0 while its blocked batch is still collecting reviews (the fix round must not start yet)
  local pr=$1 h t0 cur
  read -r h t0 < <(rb_cat "batchwait-$pr") || return 1
  [[ "$h" =~ ^[0-9a-f]{40}$ ]] && [[ "${t0:-}" =~ ^[0-9]+$ ]] || return 1
  [ $(( $(date +%s) - t0 )) -ge "$RB_TIMEOUT" ] && return 1
  [ -n "$(find "$S/rbchk-$pr-$h" -mmin -2 2>/dev/null)" ] && return 0   # re-ask GitHub at most every 2 min per PR
  cur=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$pr" --jq .head.sha 2>/dev/null)
  [ -n "$cur" ] && [ "$cur" != "$h" ] && return 1                        # head moved: nothing left to wait for
  { ! rb_cloud_on || [ -n "$(rb_cloud_body "$pr" "$h")" ]; } && [ "$(rb_bot "$pr" "$h")" != none ] && return 1
  [ -e "$S/rbchk-$pr-$h" ] || log "PR #$pr: review batch on ${h:0:8} still collecting (cloud auto-review / Codex bot); fix round waits (lesson 204)"
  touch "$S/rbchk-$pr-$h"; return 0
}
rb_source() { # pr head source cap < complete text; retain locally beside evidence
  python3 "$(dirname "${BASH_SOURCE[0]}")/review_batch/sources.py" "$S" "$1" "$2" "$3" "$4"
}
rb_combine() { # pr: if a blocked batch is pending, write ONE evidence file (a section per reviewer) and close the batch
  local pr=$1 h t0 cur cb bot v blk rep st=complete pre luna fresh
  read -r h t0 < <(rb_cat "batchwait-$pr") || return 0
  [[ "$h" =~ ^[0-9a-f]{40}$ ]] || return 0
  cur=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$pr" --jq .head.sha 2>/dev/null)
  if [ -n "$cur" ] && [ "$cur" != "$h" ]; then rb_rm "batchwait-$pr"; log "PR #$pr: review batch on ${h:0:8} superseded (head is now ${cur:0:8}); evidence left as is"; return 0; fi
  pre=$(rb_cat "review-batch-$pr-$h.pre"); luna=$(rb_cat "review-batch-$pr-$h.luna")
  cb=$(rb_cloud_body "$pr" "$h"); bot=$(rb_bot "$pr" "$h")
  v=$(printf '%s\n' "$cb" | grep -m1 -oE "^Claude review (PASS|CHANGES REQUESTED) at head $h" | sed "s/ at head $h//; s/^Claude review //")
  { [ -z "$v" ] && rb_cloud_on; } && st=TIMEOUT; [ "$bot" = none ] && st=TIMEOUT
  blk=$(printf '%s\n' "$cb" | awk '/^## Blocking findings/{f=1;next} /^## /{f=0} f')
  rep=$(printf '%s\n' "$cb" | awk '/^## Repair guidance/{f=1;next} /^## /{f=0} f')
  fresh=$(GH_NOCACHE=1 gh api "repos/$R/pulls/$pr/comments?per_page=100" --paginate --jq ".[] | select(.in_reply_to_id == null and .original_commit_id == \"$h\") | \"### \\(.path):\\(.line // .original_line) (\\(.user.login))\\n\\(.body)\\n\"" 2>/dev/null | sed 's/!\[P\([0-9]\) Badge\]([^)]*)/P\1/g' | rb_source "$pr" "$h" bot 12000) || return 1
  { echo "# Why PR #$pr left the queue (review, combined review batch on head $h, $(date -u +%FT%TZ))"
    echo "## COMBINED REVIEW BATCH (owner 2026-11-10, lesson 204): pre-review, Luna, cloud auto-review and Codex bot all reviewed head $h in parallel."
    echo "Fix ALL findings below in this round, every section; do not stop after the first one."
    [ "$st" = TIMEOUT ] && echo "Note: not every reviewer reported within $((RB_TIMEOUT / 60)) min of the pre-review block; the sections hold what was in."
    echo; echo "## 1. Pre-review (Codex autopilot, BLOCK)"; printf '%s\n' "${pre:-(pre-review output unavailable)}" | rb_source "$pr" "$h" pre 12000 || return 1
    echo; echo "## 2. C21b Luna pre-review"; printf '%s\n' "${luna:-(not run for this diff, or no output)}" | rb_source "$pr" "$h" luna 6000 || return 1
    echo; echo "## 3. Cloud auto-review: ${v:-NOT REPORTED on this head (cloud reviewer off, or still running at combine time)}"
    [ -n "$blk" ] && { echo "### Blocking findings"; printf '%s\n' "$blk"; }
    [ -n "$rep" ] && { echo "### Repair guidance"; printf '%s\n' "$rep"; }
    echo; echo "## 4. Codex bot review threads on this head (bot state: $bot)"; printf '%s\n' "${fresh:-(no inline review comments on this head)}"
  } > "$S/evidence-$pr.md.rb$$" && mv -f "$S/evidence-$pr.md.rb$$" "$S/evidence-$pr.md"
  python3 "$D/sup/primary_evidence.py" seal "$S/evidence-$pr.md" "$pr" "$h" "review-batch-$h" || return 1
  if [ "${BALOOT_HOST:-khalidWorks}" = sknana ]; then
    . "$D/sup/primary-evidence.sh"
    mirror_primary_evidence "$pr" || return 1
  fi
  : | rb_put "review-batch-$pr-$h.combined"; rb_rm "batchwait-$pr"; rm -f "$S"/rbchk-"$pr"-*
  log "PR #$pr: ONE combined review evidence for ${h:0:8} (pre-review BLOCK, Luna $([ -n "$luna" ] && echo yes || echo no), cloud ${v:-not-reported}, bot $bot; $st after $(( ($(date +%s) - ${t0:-$(date +%s)}) / 60 )) min) (lesson 204)"
}
