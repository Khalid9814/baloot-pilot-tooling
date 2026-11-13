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
RULE = ("EVIDENCE HEADS (supervisor 2026-11-07, #1558 looped on it): a PR body may cite an earlier evidence commit (local checks, a database-lane log) "
        "when later heads differ from it only by merges of main; that is not a finding as long as the body labels it as an earlier commit. "
        "Never block because the body does not restate the newest head sha; GitHub CI on the newest head is the authority.")
p = B + "prep.sh"; s = open(p).read()
old = '    "Run the AGENTS.md Git checks first. Check the diff against AGENTS.md, '
assert s.count(old) == 1, "prep anchor"
s = s.replace(old, '    "' + RULE + '" \\\n' + old)
shutil.copy(p, p + ".bak-sh" + ts); open(p, "w").write(s); print("ok prep")
p = B + "baloot.sh"; s = open(p).read()
old = "Block only for real defects:"
assert s.count(old) == 1, "baloot anchor"
s = s.replace(old, RULE + "\n" + old)
shutil.copy(p, p + ".bak-sh" + ts); open(p, "w").write(s); print("ok baloot")
p = B + "autoreview/cloud/system.md"; s = open(p).read()
s = s.rstrip("\n") + "\n" + RULE + "\n"
shutil.copy(p, p + ".bak-sh" + ts); open(p, "w").write(s); print("ok system.md")
