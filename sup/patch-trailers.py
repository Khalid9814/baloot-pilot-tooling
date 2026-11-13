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
ID = 'git config user.name "Baloot Autopilot (Codex)"; git config user.email "200409231+Khalid9814@users.noreply.github.com"'
HOOK = ID + '; git config core.hooksPath /home/khalid/work/baloot-autopilot3/hooks  # Codex trailers on every commit (supervisor 2026-11-07)'
for name in ("prep.sh", "baloot.sh"):
    p = B + name; s = open(p).read()
    assert s.count(ID) == 1, name
    s = s.replace(ID, HOOK)
    if name == "prep.sh":
        old = '-m "Squashed by the autopilot (supervisor marker squash-$fixpr): reachable history had to be rewritten."; then'
        assert s.count(old) == 1
        s = s.replace(old, '-m "Squashed by the autopilot (supervisor marker squash-$fixpr): reachable history had to be rewritten." -m "Co-Authored-By: Codex <noreply@openai.com>\nAuthored-by-agent: Codex"; then')
    shutil.copy(p, p + ".bak-tr" + ts); open(p, "w").write(s); print("ok", name)
