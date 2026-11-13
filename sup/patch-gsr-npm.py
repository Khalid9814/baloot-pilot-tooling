# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/codex-tasks/devtools/gate_slot_run.py"
s = open(p).read(); shutil.copy(p, p + f".bak-76.{int(time.time())}")
old = "    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)\n"
new = ("    env.update(TMPDIR=tmp, TMP=tmp, TEMP=tmp)\n"
       "    # Lesson 76 (#1659 09:36Z: `npm run test:verifier-targets` starts with `npm --prefix apps/api ci`, which hung ~37 min on the\n"
       "    # network and burned the whole 2400 s budget): installs inside a gate prefer the local npm cache and fail fast on a dead network.\n"
       "    env.setdefault(\"NPM_CONFIG_PREFER_OFFLINE\", \"true\")\n"
       "    env.setdefault(\"NPM_CONFIG_FETCH_TIMEOUT\", \"60000\")\n"
       "    env.setdefault(\"NPM_CONFIG_FETCH_RETRIES\", \"2\")\n"
       "    env.setdefault(\"NPM_CONFIG_AUDIT\", \"false\")\n"
       "    env.setdefault(\"NPM_CONFIG_FUND\", \"false\")\n")
assert s.count(old) == 1
s = s.replace(old, new)
open(p, "w").write(s)
print("ok")
