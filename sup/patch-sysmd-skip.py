# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/autoreview/cloud/system.md"; s = open(p).read()
old = "ANY new or changed conditional skip in tests;"
assert s.count(old) == 1
new = ("a new or changed conditional skip that lets a test pass WITHOUT running in a lane that is required to run it "
       "(Baloot convention, 74 uses on main: `url ? describe : describe.skip` / `describe.skipIf(!databaseUrl)` keeps real-postgres specs out of "
       "non-database lanes and is allowed when the lane that provides the database runs them with 0 skipped, proven by that lane's log; "
       "a latent risk that needs a future workflow edit is a non-blocking follow-up, not a blocker);")
shutil.copy(p, p + ".bak-skip" + time.strftime("%H%M")); open(p, "w").write(s.replace(old, new)); print("ok")
