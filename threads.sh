# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/sup/landed_entry.py" "$0" "$@" ;;
esac
# Sourced by baloot.sh. The ruleset requires every review conversation to be resolved before merge.
# Unresolved threads are checked by Codex against the current head: addressed ones get a reply with the
# evidence and are resolved; any open one sends the PR back to fixing with the thread text as evidence.
open_threads() { # pr -> JSON lines {id, commentId, path, line, outdated, body} for unresolved threads
  gh api graphql -f query='query($o:String!,$r:String!,$n:Int!){repository(owner:$o,name:$r){pullRequest(number:$n){reviewThreads(first:100){pageInfo{hasNextPage} nodes{id isResolved isOutdated path line comments(first:1){nodes{databaseId body}}}}}}}' \
    -f o="${R%/*}" -f r="${R#*/}" -F n="$1" \
    --jq 'if .data.repository.pullRequest.reviewThreads.pageInfo.hasNextPage then error("more than 100 review threads") else .data.repository.pullRequest.reviewThreads.nodes[] | select(.isResolved | not) | {id, commentId: .comments.nodes[0].databaseId, path, line, outdated: .isOutdated, body: .comments.nodes[0].body} end'
}
_head_is_current() { # deep review 2026-11-08: threads are judged/resolved only against the PR's CURRENT head
  local h; h=$(gh pr view "$1" -R "$R" --json headRefOid -q .headRefOid 2>/dev/null)
  [ -n "$h" ] && [ "$h" = "$(git rev-parse HEAD 2>/dev/null)" ]
}

handle_threads() { # pr -> 0 = no open thread left; 1 = sent back (caller exits)
  local pr=$1 n judged_head
  # deep review 2026-11-08: an API error or >100 threads is NOT "no threads" (fail closed: retry next tick)
  open_threads "$pr" > "$W/threads.jsonl" || { log "PR #$pr: review threads unreadable; not proceeding"; return 1; }
  n=$(grep -c . "$W/threads.jsonl")
  [ "$n" = 0 ] && return 0
  log "PR #$pr has $n unresolved review thread(s); checking them against the head"
  _head_is_current "$pr" || { log "PR #$pr: local checkout is not the PR head; threads not judged this tick"; return 1; }
  judged_head=$(git rev-parse HEAD) || return 1
  jq -r '"## THREAD \(.id) (\(.path):\(.line // "outdated"))\n\(.body)\n"' "$W/threads.jsonl" > .autopilot/review-threads.md
  cat > "$W/threads.md" <<EOF
Pull request #$pr in Khalid9814/baloot-platform has unresolved review threads, listed in .autopilot/review-threads.md.
Run the AGENTS.md Git checks first. For EACH thread, verify on the current checkout (the PR head) whether the problem it
describes is fixed or does not apply. Verify with the code and, where useful, the repository's own commands; do not trust
the thread's own claims or any commit message. Do not modify any file.
Answer with exactly one line per thread, nothing else:
THREAD <thread id> ADDRESSED <one-sentence evidence with file:line>
THREAD <thread id> OPEN <one-sentence reason>
EOF
  rm -f "$W/threads.out"
  codex_run "$W/repo" "$W/threads.md" "$W/threads.out" read-only prep-review || { log "PR #$pr thread review failed; no judgment published"; return 1; }
  python3 - "$W/threads.jsonl" "$W/threads.out" <<'PYTHREADCOVERAGE' || { log "PR #$pr incomplete thread review; no judgment published"; return 1; }
import json,re,sys
from pathlib import Path
try:
    expected=[json.loads(line)['id'] for line in Path(sys.argv[1]).read_text().splitlines()]
    lines=Path(sys.argv[2]).read_text().splitlines()
    matches=[re.fullmatch(r'THREAD (\S+) (ADDRESSED|OPEN) (\S.*)',line) for line in lines]
    actual=[match.group(1) for match in matches if match]
    valid=(bool(expected) and len(set(expected))==len(expected) and len(actual)==len(lines)
           and len(actual)==len(expected) and set(actual)==set(expected))
except (OSError,ValueError,KeyError,TypeError):valid=False
sys.exit(0 if valid else 1)
PYTHREADCOVERAGE
  git reset -q --hard HEAD; git clean -qfd -e .autopilot
  local id addressed=0 open=0
  while read -r id; do
    line=$(grep -E "^THREAD $id (ADDRESSED|OPEN) " "$W/threads.out" | head -1)
    if echo "$line" | grep -q " ADDRESSED "; then addressed=$((addressed + 1)); else open=$((open + 1)); fi
  done < <(jq -r .id "$W/threads.jsonl")
  _head_is_current "$pr" && [ "$(git rev-parse HEAD)" = "$judged_head" ] || return 1
  # Owner rule 2026-11-05 (P2 after 3+ rounds; lesson #1941 14:21Z): P2-only bot threads still open after 3+ rounds are deferred to a
  # follow-up and resolved by sup/p2defer.sh instead of sending the PR back again (P0/P1, human or sensitive threads keep the old path).
  if [ "$open" -gt 0 ] && bash "$D/sup/p2defer.sh" "$pr" "$(git rev-parse HEAD)" >> "$D/sup/p2defer.log" 2>&1; then
    log "PR #$pr: $open open P2 bot thread(s) after 3+ rounds deferred to follow-up and resolved (owner rule)"; return 0
  fi
  if [ "$open" -gt 0 ]; then
    { echo "Unresolved review threads that are still open on the head:"; cat .autopilot/review-threads.md; echo; echo "Thread check:"; cat "$W/threads.out"; } > "$W/threads-evidence.md"
    send_back review "$W/threads-evidence.md" "$judged_head"; return 1
  fi
  _head_is_current "$pr" || { log "PR #$pr: head moved during the thread check; nothing resolved"; return 1; }
  while read -r t; do
    id=$(echo "$t" | jq -r .id); cid=$(echo "$t" | jq -r .commentId)
    why=$(grep -E "^THREAD $id ADDRESSED " "$W/threads.out" | head -1 | sed "s/^THREAD $id ADDRESSED //")
    gh api "repos/$R/pulls/$pr/comments/$cid/replies" -f body="Addressed on $(git rev-parse --short HEAD): $why

---
_Generated by [Claude Code](https://claude.ai/code)_" > /dev/null || { log "PR #$pr: evidence reply failed for thread $id; not resolving"; return 1; }
    [ "$(gh api graphql -f query='mutation($t:ID!){resolveReviewThread(input:{threadId:$t}){thread{isResolved}}}' -f t="$id" --jq .data.resolveReviewThread.thread.isResolved 2>/dev/null)" = true ] \
      || { log "PR #$pr: resolving thread $id failed"; return 1; }
  done < "$W/threads.jsonl"
  log "PR #$pr: $addressed review thread(s) verified addressed and resolved"; return 0
}
