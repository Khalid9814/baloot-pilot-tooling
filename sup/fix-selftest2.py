# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
p = "/home/khalid/work/baloot-autopilot3/sup/selftest.sh"
s = open(p).read()
summary = 'echo "selftest: $pass passed, $fail failed"; [ "$fail" = 0 ]'
assert s.count(summary) == 1
if "test-block-sig.sh" not in s:
    s = s.replace(summary, '# 13. lesson 74: a repeated identical review finding is detected (escalate instead of looping)\n'
                  'bash "$(dirname "$0")/test-block-sig.sh" >/dev/null 2>&1 && ok "repeat-finding signature" || bad "repeat-finding signature"\n' + summary)
open(p, "w").write(s)
print("ok")
