# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, os, glob
B = "/home/khalid/work/baloot-autopilot3/"
S = B + "baloot-state/"
ts = int(time.time())
p = B + "prep.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-101.{ts}")
def rep(old, new, cnt=1):
    global s
    assert s.count(old) == cnt, (old[:60], s.count(old))
    s = s.replace(old, new)

# 0. dedicated-slot config, before the governor pause
rep('''qslot=${BALOOT_QUEUE_SLOT:-6}
if [ "$SLOT" != "$qslot" ] && [ "$SLOT" -gt $(( allowed - 1 )) ]; then''',
'''qslot=${BALOOT_QUEUE_SLOT:-6}
# Lesson 101 (owner 2026-11-09 «مقعد خاص ل1688»): baloot-state/dedicated-slot-<N> holds a TASK_CODE prefix. That slot (khalidWorks only)
# works ONLY on PRs whose title carries "(<prefix>..." and on items of baloot-state/dedicated-queue/; every other slot skips them.
DED=""; [ "${BALOOT_HOST:-khalidWorks}" = khalidWorks ] && [ -s "$S/dedicated-slot-$SLOT" ] && DED=$(head -1 "$S/dedicated-slot-$SLOT" | tr -cd 'A-Za-z0-9._-')
DEDALL=$(cat "$S"/dedicated-slot-* 2>/dev/null | tr -cd 'A-Za-z0-9._\\n-' | sort -u)
DED_PRIO=""
if [ -z "$DED" ] && [ "$SLOT" != "$qslot" ] && [ "$SLOT" -gt $(( allowed - 1 )) ]; then''')

# 1. fix candidates: dedicated slot keeps only its PRs; others drop dedicated PRs
rep('''  [ -n "$NEWORD" ] && ORDERED=$NEWORD
fi
''', '''  [ -n "$NEWORD" ] && ORDERED=$NEWORD
fi
if [ -n "$DEDALL" ]; then  # lesson 101
  _dord=""
  for c in $ORDERED; do
    _t=$(gh pr view "$c" -R "$R" --json title -q .title 2>/dev/null); _m=0
    for _d in $DEDALL; do case "$_t" in *"($_d"*) _m=1 ;; esac; done
    if [ -n "$DED" ]; then case "$_t" in *"($DED"*) _dord="$_dord $c" ;; esac
    elif [ "$_m" = 0 ]; then _dord="$_dord $c"; fi
  done
  ORDERED=$_dord
fi
''')
# 2. no adopting in the dedicated slot
rep('''[ -z "$fixpr" ] && [ "$cap" = 0 ] && [ ! -s "$S/focus-only.txt" ] && adopt=''',
    '''[ -z "$DED" ] && [ -z "$fixpr" ] && [ "$cap" = 0 ] && [ ! -s "$S/focus-only.txt" ] && adopt=''')
# 3. dedicated slot: take its own queue item (gated) instead of the WIP cap / priority-task exit
rep('''[ -z "$fixpr" ] && [ -z "$adopt" ] && [ "$cap" = 1 ] && exit 0''', '''[ -z "$DED" ] && [ -z "$fixpr" ] && [ -z "$adopt" ] && [ "$cap" = 1 ] && exit 0''')
rep('''# never pick the same roadmap item before its PR exists).
[ "$cap" = 1 ] && exit 0
''', '''# never pick the same roadmap item before its PR exists).
if [ -n "$DED" ]; then  # lesson 101: the dedicated slot opens only its own queued slices (WIP cap and focus pause do not apply)
  for _dc in $(ls "$S/dedicated-queue"/*.md 2>/dev/null | sort); do
    _dok=1
    for _g in $(grep -m1 '^GATE-TASK-MERGED:' "$_dc" | sed 's/^GATE-TASK-MERGED://'); do
      gh pr list -R "$R" --state merged --search "$_g in:title" --limit 20 --json title --jq '.[].title' 2>/dev/null | grep -qF "($_g)" || { _dok=0; break; }
    done
    # never open a slice while a PR of this dedication is still open (one slice at a time)
    gh pr list -R "$R" --state open --limit 100 --json title --jq '.[].title' 2>/dev/null | grep -qF "($DED" && _dok=0
    [ "$_dok" = 1 ] && { DED_PRIO="$S/priority-task.inflight-slot$SLOT-$(date -u +%m%d%H%M).md"; mv "$_dc" "$DED_PRIO" && break; DED_PRIO=""; }
  done
  [ -z "$DED_PRIO" ] && { log "dedicated slot $SLOT ($DED): nothing to fix or open now"; exit 0; }
  log "dedicated slot $SLOT ($DED): opening $(head -1 "$DED_PRIO" | cut -c1-100)"
fi
[ -z "$DED" ] && [ "$cap" = 1 ] && exit 0
''')
rep('''[ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && exit 0
''', '''[ -z "$DED_PRIO" ] && [ "$SLOT" != "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && exit 0
''')
rep('''if [ -n "$(find "$S/pause-new-prs" -mmin -360 2>/dev/null)" ]; then''',
    '''if [ -z "$DED_PRIO" ] && [ -n "$(find "$S/pause-new-prs" -mmin -360 2>/dev/null)" ]; then''')
rep('''if [ ! -s "$S/priority-task.md" ] && [ -d "$S/priority-queue" ]; then''',
    '''if [ -z "$DED_PRIO" ] && [ ! -s "$S/priority-task.md" ] && [ -d "$S/priority-queue" ]; then''')
rep('''if [ -s "$S/priority-task.md" ]; then
  PRIO_FILE="$S/priority-task.inflight-slot$SLOT-$(date -u +%m%d%H%M).md"; mv "$S/priority-task.md" "$PRIO_FILE"''',
'''if [ -n "$DED_PRIO" ]; then  # lesson 101
  PRIO_FILE=$DED_PRIO
  { head -1 "$PRIO_FILE" | cut -c1-200; echo "supervisor priority task (dedicated slot $SLOT)"; } > .autopilot/chosen-item.txt
  log "taking dedicated priority task: $(head -1 "$PRIO_FILE" | cut -c1-120)"
elif [ -s "$S/priority-task.md" ]; then
  PRIO_FILE="$S/priority-task.inflight-slot$SLOT-$(date -u +%m%d%H%M).md"; mv "$S/priority-task.md" "$PRIO_FILE"''')
open(p, "w").write(s)

# move the three slices to the dedicated queue, configure slot 7
os.makedirs(S + "dedicated-queue", exist_ok=True)
for f in glob.glob(S + "priority-queue/0[234]-1688-B*.md"):
    os.rename(f, S + "dedicated-queue/" + os.path.basename(f))
open(S + "dedicated-slot-7", "w").write("CI-READY-2-P1B\n")
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
101. **(2026-11-09, owner «مقعد خاص ل1688») A dedicated seat.** baloot-state/dedicated-slot-<N> holds a TASK_CODE prefix; on khalidWorks that prep slot works only on open PRs whose title carries "(<prefix>" and on items in baloot-state/dedicated-queue/ (gated by GATE-TASK-MERGED, one slice open at a time). It is exempt from the load-governor pause, the WIP cap and the focus pause; every other slot skips those PRs and never sees those items. Slot 7 is dedicated to CI-READY-2-P1B (the #1688 slices B1 -> B2 -> B3). Remove the file to end the dedication.
'''
open(p, "w").write(t)
print("ok")
