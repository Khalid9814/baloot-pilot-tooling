# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import re
A = '/home/khalid/work/baloot-autopilot3/'
helper = '''# Supervisor 2026-11-08 (lesson 44): five pushes failed today on a network blip ("Could not resolve host", sknana DNS) and each
# threw away a whole round (hours of agent work). gpush retries ONLY network/transport errors with backoff (15,30,60,120,240 s);
# hook rejections, non-fast-forward and lease failures return at once with the same output, so their existing handling is unchanged.
gpush() {
  local out rc i d
  for i in 1 2 3 4 5 6; do
    out=$(git push "$@" 2>&1); rc=$?
    [ "$rc" = 0 ] && { [ -n "$out" ] && printf '%s\\n' "$out"; return 0; }
    printf '%s' "$out" | grep -qiE 'Could not resolve host|unable to access|Failed to connect|Connection timed out|Operation timed out|Connection reset|RPC failed|early EOF|remote end hung up unexpectedly|TLS|SSL_|gnutls|502|503|504' || break
    [ "$i" = 6 ] && break
    d=$(( 15 * (1 << (i - 1)) )); [ "$d" -gt 240 ] && d=240
    echo "$(date -u +%FT%TZ) [push] network error (attempt $i), retrying in ${d}s: $(printf '%s' "$out" | tr '\\n' ' ' | head -c 160)" >> "${LOG:-/dev/null}"
    sleep "$d"
  done
  printf '%s\\n' "$out"; return "$rc"
}
'''
# prep.sh: helper before claim_pr, replace pushes
p = A + 'prep.sh'; s = open(p).read()
anchor = '# Supervisor 2026-11-08 (lesson 37'
assert s.count(anchor) == 1
s = s.replace(anchor, helper + anchor)
n0 = s.count('git push -q')
s = s.replace('$(git push -q', '$(gpush -q').replace('      git push -q origin "HEAD:$(git rev-parse --abbrev-ref HEAD)"', '      gpush -q origin "HEAD:$(git rev-parse --abbrev-ref HEAD)"')
n1 = s.count('git push -q')
open(p, 'w').write(s)
print('prep pushes replaced', n0 - n1, 'left', n1)
# baloot.sh merge slot push
p = A + 'baloot.sh'; s = open(p).read()
if 'gpush()' not in s:
    i = s.find('\nsend_back')
    assert i > 0
    s = s[:i] + '\n' + helper + s[i:]
s = s.replace('if pe=$(git push -q origin "HEAD:$br" 2>&1); then', 'if pe=$(gpush -q origin "HEAD:$br" 2>&1); then')
open(p, 'w').write(s)
open(A + 'rules/standing-lessons.md', 'a').write('44. (2026-11-08, five pushes lost to network blips, #1672 lost a full round) A network/transport failure is retried with backoff before any work is given up (gpush in prep.sh and baloot.sh). Only real rejections (hooks, non-fast-forward, lease) skip the retry.\n')
print('ok')
