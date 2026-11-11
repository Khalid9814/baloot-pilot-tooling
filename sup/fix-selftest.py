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
