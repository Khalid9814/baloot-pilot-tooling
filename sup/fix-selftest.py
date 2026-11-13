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
tail = '\n# lesson 70: guidance checker regression tests\nbash /home/khalid/work/baloot-autopilot3/sup/test-guidance-check.sh >/dev/null || { echo "FAIL guidance-check tests"; exit 1; }\n'
assert s.endswith(tail), "unexpected tail"
s = s[: -len(tail)]
summary = 'echo "selftest: $pass passed, $fail failed"; [ "$fail" = 0 ]'
assert s.count(summary) == 1
new = ('# 12. lesson 70: supervisor guidance checker blocks my three real guidance mistakes\n'
       'bash "$(dirname "$0")/test-guidance-check.sh" >/dev/null 2>&1 && ok "guidance-check G1-G4" || bad "guidance-check G1-G4"\n' + summary)
s = s.replace(summary, new)
open(p, "w").write(s)
print("fixed")
