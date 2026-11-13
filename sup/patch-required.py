# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/baloot.sh"
s = open(p).read()
old = """REQUIRED='["Quality gates","Admin web build + typecheck","Full AGENTS Gates / Governed validator chain","Security Scans","CodeQL"]'\n"""
assert s.count(old) == 1
new = """# Supervisor 2026-11-07 (root fix: the Aqar list never appears on Baloot, so #1676 waited forever on all-green CI).
# AGENTS: discover the required checks from the live ruleset of main every run; fail closed (wait) if it cannot be read.
REQUIRED=$(gh api "repos/$R/rules/branches/main" --jq '[.[] | select(.type=="required_status_checks") | .parameters.required_status_checks[].context] | unique' 2>/dev/null)
[ -n "$REQUIRED" ] && [ "$REQUIRED" != "[]" ] || REQUIRED='["__ruleset_unreadable__"]'
"""
shutil.copy(p, p + ".bak-" + time.strftime("%H%M"))
open(p, "w").write(s.replace(old, new))
print("ok")
