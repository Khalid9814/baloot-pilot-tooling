"""Lesson 53: repairs from the independent review of today's patches (findings 1-6, 11)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
A = '/home/khalid/work/baloot-autopilot3/'
NET = r"Could not resolve host|Failed to connect to|Connection timed out|Operation timed out|Connection reset by peer|RPC failed|early EOF|remote end hung up unexpectedly|The requested URL returned error: 50[234]|gnutls_handshake|SSL_ERROR|SSL_connect|Recv failure|Send failure"

def rep(s, old, new, n=1, tag=''):
    c = s.count(old)
    assert c == n, f'{tag}: expected {n} got {c}'
    return s.replace(old, new)

# ---------- prep.sh
p = A + 'prep.sh'; s = open(p).read()
# F5: precise network-error pattern in gpush and lesson-50 checks
old_gp = "grep -qiE 'Could not resolve host|unable to access|Failed to connect|Connection timed out|Operation timed out|Connection reset|RPC failed|early EOF|remote end hung up unexpectedly|TLS|SSL_|gnutls|502|503|504'"
s = rep(s, old_gp, f"grep -qE '{NET}'", 1, 'gpush pattern')
old_50 = "grep -qiE 'Could not resolve host|unable to access|Failed to connect|Connection timed out|Operation timed out|Connection reset|RPC failed|early EOF|remote end hung up'"
s = rep(s, old_50, f"grep -qE '{NET}'", 2, 'lesson50 pattern')
# F1: infra-only evidence -> no Codex run, no no-change exit; re-run the gate directly
old = '''  codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
  bodyupd=""'''
s = rep(s, old, '''  # Lesson 53 (review finding 1): infra-only evidence (timeout/lock, no real failure) needs no agent round; re-run the gate.
  if [ -n "${_infra_only:-}" ]; then
    log "PR #$fixpr: last result was infrastructure-only; re-running the local gate without Codex"
  else
    codex_run "$W/repo" "$W/fix.md" "$W/fix.out"
  fi
  bodyupd=""''', 1, 'codex wrap')
old = '''  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] && [ ! -e "$S/squash-$fixpr" ] && [ -z "$bodyupd" ]; then'''
s = rep(s, old, '''  if [ "$(git rev-parse HEAD)" = "$(git rev-parse "origin/$br")" ] && [ ! -e "$S/squash-$fixpr" ] && [ -z "$bodyupd" ] && [ -z "${_infra_only:-}" ]; then''', 1, 'nochange')
# F4: runnable check only for the queue slot; A1-gated / A1 items are not counted as runnable (their picker has extra gates)
old = '''_qrunnable=0
for _qc in "$S/priority-queue"/*.md; do
  [ -e "$_qc" ] || continue
  _qok=1'''
s = rep(s, old, '''_qrunnable=0
[ "$SLOT" = "$QUEUE_SLOT" ] && for _qc in "$S/priority-queue"/*.md; do
  [ -e "$_qc" ] || continue
  # review finding 4: GATE-A1-DONE and the A1 cap are evaluated only by the real picker; never count such items as runnable here
  grep -q '^GATE-A1-DONE:' "$_qc" && continue
  head -1 "$_qc" | sed 's/^# *//' | grep -qE '^A1-[0-9]+' && continue
  _qok=1''', 1, 'qrunnable')
open(p, 'w').write(s)

# ---------- baloot.sh gpush pattern
p = A + 'baloot.sh'; s = open(p).read()
s = rep(s, old_gp, f"grep -qE '{NET}'", 1, 'baloot gpush')
open(p, 'w').write(s)

# ---------- gate.sh: F6 gate_failures awk must not treat "### TIMEOUT" as a command header
p = A + 'gate.sh'; s = open(p).read()
s = rep(s, "awk '/^### /&&!/^### (FAILED|took)/{n=0; delete buf; hdr=$0; next}", "awk '/^### /&&!/^### (FAILED|took|TIMEOUT)/{n=0; delete buf; hdr=$0; next}", 1, 'awk')
s = rep(s, "       /^### took/{next} {buf[n++]=$0}' \"$1\"", "       /^### (took|TIMEOUT)/{next} {buf[n++]=$0}' \"$1\"", 1, 'awk2')
open(p, 'w').write(s)

# ---------- gate-summary.sh header text
p = A + 'gate-summary.sh'; s = open(p).read()
s = rep(s, 'local CI gate timed out twice, NOT a code failure', 'local CI gate timed out, NOT a code failure', 1, 'header')
open(p, 'w').write(s)

# ---------- clean-runs.sh: F3 safe npm-cache test, F11 mutual exclusion
p = A + 'clean-runs.sh'; s = open(p).read()
old = "  find /tmp -mindepth 1 -maxdepth 1 -type d -name 'npm-cache-*' -mtime +0 -exec rm -rf {} + 2>/dev/null"
s = rep(s, old, '''  # review finding 3: the top dir mtime is ~creation time; a cache is idle only if NOTHING under it changed for a day
  for _nc in /tmp/npm-cache-*/; do
    [ -d "$_nc" ] || continue
    [ -n "$(find "$_nc" -newermt '-1 day' -print -quit 2>/dev/null)" ] && continue
    rm -rf "$_nc"
  done''', 1, 'npmcache')
first_nl = s.index('\n')
s = s[:first_nl + 1] + '# review finding 11: one clean-runs at a time per host (several slots may start it in the same second)\nexec 8>/tmp/baloot-clean-runs.lock; flock -n 8 || exit 0\n' + s[first_nl + 1:]
open(p, 'w').write(s)

# ---------- watchdog.py: F2 never mix sknana [prepN] lines into khalidWorks slot checks; lock timeout ends a wait
p = A + 'watchdog.py'; s = open(p).read()
old = '''    with open(S + "/sknana-log.txt", errors="replace") as f:
        lines += f.readlines()[-15000:]'''
s = rep(s, old, '''    with open(S + "/sknana-log.txt", errors="replace") as f:
        # review finding 2: sknana slots log the same "[prepN]" prefixes; tag them so per-slot checks only see khalidWorks lines
        lines += [re.sub(r"\\[prep(\\d)\\]", r"[sk-prep\\1]", x) for x in f.readlines()[-15000:]]''', 1, 'sknana tag')
old = '''        elif "local gate queued: both heavy-check slots busy" in msg:
            q_since = t'''
s = rep(s, old, '''        elif "local gate queued: both heavy-check slots busy" in msg:
            q_since = t
        elif "local gate lock wait timed out" in msg and q_since is not None:
            q_sec += (t - q_since).total_seconds(); q_since = None''', 1, 'locktimeout')
open(p, 'w').write(s)

open(A + 'rules/standing-lessons.md', 'a').write('53. (2026-11-08, independent review of lessons 33-52) Every batch of pilot patches gets an independent read-only review before the day ends; its P1 findings are fixed at once. Fixed: infra-only evidence re-runs the gate without Codex (no wasted agent round, no skipped gate); sknana log lines are tagged so they never mix into khalidWorks slot checks; npm caches are deleted only when nothing in them changed for a day; the queue-slot runnable check ignores A1-gated items; network-error detection uses exact transport phrases; gate_failures handles ### TIMEOUT; clean-runs is mutually exclusive.\n')
open('/home/khalid/work/codex-tasks/claude-ledger.md', 'a').write('- 2026-11-08T18:00Z INDEPENDENT REVIEW of lessons 33-52 (subagent, read-only): 4 P1 + 8 P2. Fixed now (lesson 53): F1 infra-only -> gate rerun without Codex; F2 watchdog sknana prefix tag + lock-timeout ends wait; F3 npm-cache idle test by content; F4 qrunnable queue-slot only, A1 items excluded; F5 exact net-error phrases (prep+baloot); F6 TIMEOUT in gate_failures; F11 clean-runs flock. Open P2: F7 (PR-caused timeout never counted), F8 R12 weaker than prep heal, F9 prompt contradiction gate.py subcommands, F10 body applied before push, F12 minor.\n')
print('ok')
