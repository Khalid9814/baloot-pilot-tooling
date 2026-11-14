#!/usr/bin/env python3
"""Insert the snapshot guard after the shebang of the given scripts; atomic replace (new inode)."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os, sys, shutil, time

GUARD = '''# Supervisor 2026-11-04 (ROOT FIX): bash reads a running script from disk as it executes, so ANY in-place edit of this
# file while a slot runs it shifts the bytes under it (slot 6 died with a syntax error at 08:43Z right after its gate passed,
# and the finished CI-NIGHTLY-SECURITY task was lost before push). Every run now executes a private, immutable snapshot.
if [ -z "${BALOOT_SNAPSHOT:-}" ]; then
  python3 -B /home/khalid/work/baloot-autopilot3/sup/prep/snapshot.py --retire || :
  _snap=$(mktemp /tmp/baloot-snap-XXXXXX.sh) && cp "$0" "$_snap" && BALOOT_SNAPSHOT="$_snap" exec bash "$_snap" "$@"
  echo "snapshot guard failed; refusing to run the live file" >&2; exit 1
fi
exec {BALOOT_SNAPSHOT_FD}< "$BALOOT_SNAPSHOT" || exit 1
flock -s "$BALOOT_SNAPSHOT_FD" || exit 1
'''

for p in sys.argv[1:]:
    s = open(p).read()
    if 'BALOOT_SNAPSHOT' in s:
        print(p, 'already guarded'); continue
    first, rest = s.split('\n', 1)
    assert first.startswith('#!'), p
    shutil.copy2(p, p + '.bak-snap-' + time.strftime('%m%d%H%M', time.gmtime()))
    tmp = p + '.tmp-snap'
    with open(tmp, 'w') as f:
        f.write(first + '\n' + GUARD + rest)
    os.chmod(tmp, os.stat(p).st_mode)
    os.replace(tmp, p)
    print(p, 'guarded')
