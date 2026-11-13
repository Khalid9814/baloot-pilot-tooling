# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = '/home/khalid/work/baloot-autopilot3/prep.sh'
s = open(p).read()
old = '''QIDLE=0
[ "$SLOT" = "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && [ -n "$(find "$S/choose-notask.key" -mmin -60 2>/dev/null)" ] \\
  && ! ls "$S/priority-queue"/*.md > /dev/null 2>&1 && QIDLE=1'''
assert s.count(old) == 1
new = '''QIDLE=0
# Lesson 51 (2026-11-08, #1647 split): a queued item whose GATE-MERGED PRs are not merged yet cannot run; counting it made the
# queue slot skip fixing and sit idle until the gate opened. Only RUNNABLE items (gates met, or no gate) keep the slot on the queue.
_qrunnable=0
for _qc in "$S/priority-queue"/*.md; do
  [ -e "$_qc" ] || continue
  _qok=1
  for _g in $(grep -m1 '^GATE-MERGED:' "$_qc" | sed 's/^GATE-MERGED://'); do
    _st=$(gh pr view "$_g" -R "$R" --json state -q .state 2>/dev/null)
    [ "$_st" = MERGED ] || [ "$_st" = CLOSED ] || { _qok=0; break; }
  done
  [ "$_qok" = 1 ] && { _qrunnable=1; break; }
done
[ "$SLOT" = "$QUEUE_SLOT" ] && [ ! -s "$S/priority-task.md" ] && [ -n "$(find "$S/choose-notask.key" -mmin -60 2>/dev/null)" ] \\
  && [ "$_qrunnable" = 0 ] && QIDLE=1'''
s = s.replace(old, new)
open(p, 'w').write(s)
open('/home/khalid/work/baloot-autopilot3/rules/standing-lessons.md', 'a').write('51. (2026-11-08, #1647 split) A queued item that cannot run yet (GATE-MERGED not met) must not change any slot behaviour: the queue slot decides "queue or fix" from RUNNABLE items only, otherwise it idles until the gate opens.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T17:42Z ROOT FIX lesson 51: QIDLE counted gated (not runnable) priority-queue items -> queue slot would idle until #1647 merged; now counts runnable items only.\n')
print('ok')
