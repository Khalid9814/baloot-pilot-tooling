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
B = "/home/khalid/work/baloot-autopilot3/"
# 1) gate-summary.sh: replace Aqar after-edit lines with Baloot ones; honour the ci-only marker.
p = B + "gate-summary.sh"; s = open(p).read()
old1 = '''    "Never create a new delivery/evidence/* file for a gate repair (generic names collide with other PRs); record it in this task's own evidence file." \\
    "After all edits: git add -A; node scripts/code-map/generate.mjs; python3 -S scripts/generate_package_file_manifest.py; python3 -S scripts/readme_package_counts.py; git add -A; run npm run -s code-map:check LAST." \\'''
new1 = '''    "Never create an evidence/admission file in the repository for a gate repair; record LIBRARY_ADMISSION and the repair note in the PR body." \\
    "$GATE_RERUN_LINE" \\'''
assert s.count(old1) == 1, "gs1"
old2 = '  printf \'%s\\n\' \\\n    "The local CI gate failed on your commit.'
assert s.count(old2) == 1, "gs2"
new2 = '''  local GATE_RERUN_LINE="After all edits: git add -A; if you changed packages/game-protocol/src run npm run generate:game-protocol; git add -A; re-run python3 /home/khalid/work/codex-tasks/devtools/gate.py \\"\\$PWD\\" --base origin/main LAST."
  local _cp=${pr:-${fixpr:-${adopt:-}}}
  [ -n "$_cp" ] && [ -f "/home/khalid/work/baloot-autopilot3/baloot-state/github-ci-only-$_cp" ] && GATE_RERUN_LINE="Owner exception (#1527 c6699296350) for this PR: do NOT run gate.py or any heavy suite locally. Re-run only the failing light command(s) and the focused tests of files you changed, plus git diff --check; GitHub CI judges heavy lanes after push."
''' + old2
s = s.replace(old1, new1).replace(old2, new2)
shutil.copy(p, p + ".bak-" + ts); open(p, "w").write(s)
# 2) prep.sh: ci-only PRs get a light GATE_PROMPT in fix/implement prompts.
p = B + "prep.sh"; s = open(p).read()
anchor = 'if [ -n "$adopt" ] && ! claim_pr "$adopt"; then log "PR #$adopt is claimed by another slot/host; skipping"; adopt=""; fi\n'
assert s.count(anchor) == 1, "prep"
add = anchor + '''_cp=${fixpr:-$adopt}
if [ -n "$_cp" ] && [ -f "$S/github-ci-only-$_cp" ]; then  # owner exception #1527 c6699296350
  GATE_PROMPT='Owner exception (#1527 c6699296350) for this PR: do NOT run gate.py or any heavy suite locally. Before you commit run only git diff --check and the focused tests of the files you changed; GitHub CI judges the heavy lanes after push.'
fi
'''
shutil.copy(p, p + ".bak-" + ts); open(p, "w").write(s.replace(anchor, add))
print("ok")
