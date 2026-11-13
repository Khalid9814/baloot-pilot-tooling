# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
B = "/home/khalid/work/baloot-autopilot3/"
ts = int(time.time())
# 1. cloud reviewer: follow-up registry keyed by thread id, duplicates dropped
p = B + "baloot-autoreview-cloud.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-107.{ts}")
old = '''  printf '%s\\n' "$body" | awk -v n="$n" -v q="$S/priority-queue" '
    /^## FOLLOWUP /{slug=$3; gsub(/[^a-z0-9-]/,"",slug); f=q "/02-followup-pr" n "-" slug ".md"; print "# FOLLOWUP from cloud review of PR #" n ": " slug > f; print "GATE-MERGED: " n >> f; next}
    /^## /{f=""} f!=""{print >> f}'
'''
new = '''  # Lesson 107 (Aqar transfer item 9): a follow-up's identity is its GitHub review THREAD ID (PRRT_...), recorded once in
  # baloot-state/followup-registry.tsv (key, source PR, file, time); a registered thread or an already queued/taken/done title is never queued again.
  _fq=$(mktemp -d)
  printf '%s\\n' "$body" | awk -v n="$n" -v q="$_fq" '
    /^## FOLLOWUP /{slug=$3; gsub(/[^a-z0-9-]/,"",slug); f=q "/02-followup-pr" n "-" slug ".md"; print "# FOLLOWUP from cloud review of PR #" n ": " slug > f; print "GATE-MERGED: " n >> f; next}
    /^## /{f=""} f!=""{print >> f}'
  for _nf in "$_fq"/*.md; do
    [ -e "$_nf" ] || continue
    _tid=$(grep -m1 -oE 'PRRT_[A-Za-z0-9_-]+' "$_nf"); _th=$(head -1 "$_nf" | sed 's/^# FOLLOWUP from cloud review of PR #[0-9]*: //')
    _key=${_tid:-"#$n $_th"}
    if cut -f1 "$S/followup-registry.tsv" 2>/dev/null | grep -qxF "$_key"; then alog "FOLLOWUP for #$n dropped: already registered ($_key)"; continue; fi
    if grep -lsF "FOLLOWUP from cloud review of PR #$n: $_th" "$S"/priority-queue/*.md "$S"/priority-task.* "$S"/dedicated-queue/*.md 2>/dev/null | grep -q .; then
      alog "FOLLOWUP for #$n dropped as duplicate ($_th already queued/taken)"; continue
    fi
    printf '%s\\t%s\\t%s\\t%s\\n' "$_key" "$n" "$(basename "$_nf")" "$(date -u +%FT%TZ)" >> "$S/followup-registry.tsv"
    [ -e "$S/priority-queue/$(basename "$_nf")" ] && { alog "FOLLOWUP $(basename "$_nf") already queued; kept existing"; continue; }
    mv "$_nf" "$S/priority-queue/"
  done
  rm -rf "$_fq"
'''
assert s.count(old) == 1
s = s.replace(old, new)
old2 = '''  jobmsg=$(printf 'Claude review job pr=%s sha=%s rounds=%s\\n\\nSTANDING LESSONS'''
new2 = '''  jobmsg=$(printf 'Claude review job pr=%s sha=%s rounds=%s\\n\\nFOLLOWUP RULE (lesson 107): every "## FOLLOWUP <slug>" block you write MUST contain a line "THREAD-ID: <the GitHub review thread id PRRT_...>" it defers, and after deferring you MUST reply to and RESOLVE that thread so no later pass defers it again.\\n\\nSTANDING LESSONS'''
assert s.count(old2) == 1
s = s.replace(old2, new2)
open(p, "w").write(s)
# 2. prep.sh: follow-ups from the same source PR run one at a time (source read from the content too)
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-107.{ts}")
old = '''    [ "$ok" = 1 ] && { qn="$cand"; break; }
  done
  [ -n "$qn" ] && mv "$qn" "$S/priority-task.md"'''
new = '''    # Lesson 107 (Aqar transfer item 9): follow-ups from the SAME source PR run one after another; the source is read from the
    # file name or the content (re-queued items are renamed), and other slots' in-flight items, claims and open PR titles are checked.
    if [ "$ok" = 1 ]; then
      _src=$(basename "$cand" | sed -n 's/.*followup-pr\\([0-9][0-9]*\\)-.*/\\1/p')
      [ -n "$_src" ] || _src=$(head -3 "$cand" | grep -oE 'FOLLOWUP from cloud review of PR #[0-9]+|FOLLOWUP-[0-9]+' | grep -oE '[0-9]+' | head -1)
      if [ -n "$_src" ]; then
        _fpat="FOLLOWUP from cloud review of PR #$_src\\b|FOLLOWUP-$_src\\b|findings from PR #$_src\\b"
        grep -qsE "$_fpat" "$S"/priority-task.inflight-slot* && ok=0
        for _cf in "$S"/claims/*; do [ -e "$_cf" ] && [ "$(basename "$_cf")" != "slot$SLOT" ] && grep -qsE "$_fpat" "$_cf" && ok=0; done
        [ "$ok" = 1 ] && gh pr list -R "$R" --state open --limit 200 --json title --jq '.[].title' 2>/dev/null | grep -q "FOLLOWUP-$_src" && ok=0
      fi
    fi
    [ "$ok" = 1 ] && { qn="$cand"; break; }
  done
  [ -n "$qn" ] && mv "$qn" "$S/priority-task.md"'''
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new)
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
107. **(2026-11-09, Aqar transfer item 9) One follow-up per review thread, one follow-up per source PR at a time.** The cloud reviewer must put `THREAD-ID: PRRT_...` in every FOLLOWUP block and resolve the deferred thread; baloot-autoreview-cloud.sh records each follow-up in baloot-state/followup-registry.tsv by thread id (or PR + title) and drops a thread that is already registered, queued or taken. prep.sh releases follow-ups of the same source PR one after another (source from file name or content; in-flight items, other slots' claims and open PR titles checked).
'''
open(p, "w").write(t)
print("ok")
