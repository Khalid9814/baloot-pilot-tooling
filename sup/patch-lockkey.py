# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
t = int(time.time())
# nm-cache.sh: stamp node_modules with the key it was installed for
p = "/home/khalid/work/baloot-autopilot3/nm-cache.sh"
s = open(p).read(); shutil.copy(p, p.replace("nm-cache.sh", f"bak-nm-cache.sh.84.{t}"))
old_hit = '  if [ "$ok" = 1 ]; then touch "$entry/used" 2>/dev/null; echo "nm-cache: HIT $name-$key (hard-linked)"; exit 0; fi\n'
new_hit = '  if [ "$ok" = 1 ]; then touch "$entry/used" 2>/dev/null; echo "$key" > "$dir/node_modules/.baloot-lock-key" 2>/dev/null; echo "nm-cache: HIT $name-$key (hard-linked)"; exit 0; fi\n'
assert s.count(old_hit) == 1; s = s.replace(old_hit, new_hit)
old_inst = 'install_plain || exit 1\n'
new_inst = ('install_plain || exit 1\n'
            '# Lesson 84 (Aqar transfer item 3): stamp the tree with the lock key it was installed for; gate.sh re-syncs when they differ.\n'
            'echo "$key" > "$dir/node_modules/.baloot-lock-key" 2>/dev/null\n')
assert s.count(old_inst) == 1; s = s.replace(old_inst, new_inst)
# the published cache copy must not carry the stamp of one consumer (it is rewritten on every hit anyway)
s = s.replace('    rm -rf "$tmp/node_modules/.prisma"\n', '    rm -rf "$tmp/node_modules/.prisma" "$tmp/node_modules/.baloot-lock-key"\n', 1)
open(p, "w").write(s)
# gate.sh: before any check, node_modules must match the CURRENT package-lock.json (after a main merge the lock may have changed)
g = "/home/khalid/work/baloot-autopilot3/gate.sh"
s = open(g).read(); shutil.copy(g, g.replace("gate.sh", f"bak-gate.sh.84.{t}"))
anchor = '  gate_run "python3 -B /home/khalid/work/baloot-autopilot3/removed-tests.py $base"\n'
assert s.count(anchor) == 1
add = ('  # Lesson 84 (Aqar transfer item 3): after merging main, package-lock.json may differ from the lock node_modules was installed for;\n'
       '  # checks/generators on the old tree pass locally and fail on CI. Re-sync (cache hit ~5 s) whenever the stamped key differs.\n'
       '  local _lsd _lsn _lsk\n'
       '  for _lsd in "$PWD:root" "$PWD/apps/api:api"; do\n'
       '    _lsn=${_lsd##*:}; _lsd=${_lsd%:*}; [ -f "$_lsd/package-lock.json" ] || continue\n'
       '    _lsk=$(printf \'%s %s\' "$(node -v)" "$(sha256sum "$_lsd/package-lock.json" | cut -d\' \' -f1)" | sha256sum | cut -c1-20)\n'
       '    [ "$(cat "$_lsd/node_modules/.baloot-lock-key" 2>/dev/null)" = "$_lsk" ] || gate_run "bash /home/khalid/work/baloot-autopilot3/nm-cache.sh \\"$_lsd\\" $_lsn > /dev/null"\n'
       '  done\n')
s = s.replace(anchor, add + anchor)
open(g, "w").write(s)
print("ok")
