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
p = B + "baloot.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-90.{ts}")
old = '''  if premerge_main; then
    # Supervisor 2026-10-31 (root fix, #1788/#1782'''
new = '''  if premerge_main; then
    # Lesson 90 (Aqar item 4): check the MERGED tree before pushing it (fast verifiers, ~1 s each), so a bad merge never costs a CI round.
    _qc_fail=""
    for _qc in verify:game-protocol verify:game-protocol-contract-index verify:policy-split verify:file-size-budget verify:ts-import-boundaries verify:dart-import-boundaries lint; do
      node -e 'process.exit((require("./package.json").scripts||{})[process.argv[1]]?0:1)' "$_qc" 2>/dev/null || continue
      timeout 300 npm run -s "$_qc" > "$W/qc-$_qc.log" 2>&1 || _qc_fail="$_qc_fail $_qc"
    done
    if [ -n "$_qc_fail" ]; then
      { echo "The slot merged origin/main into this PR and these fast checks failed on the MERGED tree:$_qc_fail. Merge main into the branch, fix them, and re-run them."; for _q in $_qc_fail; do echo; echo "## npm run $_q"; tail -40 "$W/qc-$_q.log"; done; } > "$W/conflict.txt"
      log "PR #$next merged tree fails quick checks:$_qc_fail; sent back before push"
      pr=$next; send_back checks "$W/conflict.txt"; exit 0
    fi
    # Supervisor 2026-10-31 (root fix, #1788/#1782'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "premerge.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-90.{ts}")
old = '''    git add -A
  fi
  # Supervisor 2026-10-29 (root fix): the A1-49'''
new = '''    # Lesson 90: Baloot names them generate:<n> / verify:<n>. Regenerate each tracked one (code-map stays ignored by policy; game-protocol done above).
    for _gen in $(node -e 'const s=require("./package.json").scripts||{};for(const k of Object.keys(s)){const m=k.match(/^generate:(.+)$/);if(m&&s["verify:"+m[1]]&&m[1]!=="code-map"&&m[1]!=="game-protocol")console.log(k)}' 2>/dev/null); do
      regen_run npm run -s "$_gen" || return 1
    done
    git add -A
  fi
  # Supervisor 2026-10-29 (root fix): the A1-49'''
assert s.count(old) == 1
s = s.replace(old, new); open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; s = open(p).read()
s += '''
90. **(2026-11-09, Aqar transfer item 4) Check the merged tree before pushing it.** After the merge slot merges origin/main, it runs the fast verifiers (verify:game-protocol, verify:game-protocol-contract-index, verify:policy-split, verify:file-size-budget, verify:ts-import-boundaries, verify:dart-import-boundaries, lint; about 1 s each) and sends the PR back with their output instead of pushing a broken merge into CI. premerge.sh also regenerates every Baloot generate:<n> that has a verify:<n> (except the ignored code map).
'''
open(p, "w").write(s)
print("ok")
