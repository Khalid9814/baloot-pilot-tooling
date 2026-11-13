# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
ts = time.strftime("%H%M")
p = "/home/khalid/work/baloot-autopilot3/sup/claim.sh"; s = open(p).read()
old = '  release) rm -rf "$L"; exit 0 ;;'
assert s.count(old) == 1
new = '''  # Supervisor 2026-11-07 (root fix, #1558 double claim): a release only removes the lock its OWN holder took. A slot that never
  # held the lock (or a late EXIT trap) used to delete another slot's claim, so a second host could take the same PR.
  release)
    host=${3:-}; pid=${4:-}
    if [ -n "$host" ] && [ -n "$pid" ] && [ -d "$L" ]; then
      read -r h p < "$L/holder" 2>/dev/null || true
      [ "${h:-} ${p:-}" = "$host $pid" ] || exit 0
    fi
    rm -rf "$L"; exit 0 ;;'''
shutil.copy(p, p + ".bak-" + ts); open(p, "w").write(s.replace(old, new)); print("ok claim.sh")
p = "/home/khalid/work/baloot-autopilot3/prep.sh"; s = open(p).read()
o1 = '$KW_SSH "bash /home/khalid/work/baloot-autopilot3/sup/claim.sh release $1" 2>/dev/null'
assert s.count(o1) == 1
s = s.replace(o1, '$KW_SSH "bash /home/khalid/work/baloot-autopilot3/sup/claim.sh release $1 sknana $$" 2>/dev/null')
import re
m = re.search(r'bash "\$D/sup/claim\.sh" release "\$1"[^;]*;', s)
assert m, "kw release"
print("kW release:", m.group(0))
s = s[:m.start()] + 'bash "$D/sup/claim.sh" release "$1" khalidWorks $$;' + s[m.end():]
shutil.copy(p, p + ".bak-rel" + ts); open(p, "w").write(s); print("ok prep.sh")
