p = "/home/khalid/work/baloot-autopilot3/sup/selftest.sh"
s = open(p).read()
summary = 'echo "selftest: $pass passed, $fail failed"; [ "$fail" = 0 ]'
assert s.count(summary) == 1
if "test-block-sig.sh" not in s:
    s = s.replace(summary, '# 13. lesson 74: a repeated identical review finding is detected (escalate instead of looping)\n'
                  'bash "$(dirname "$0")/test-block-sig.sh" >/dev/null 2>&1 && ok "repeat-finding signature" || bad "repeat-finding signature"\n' + summary)
open(p, "w").write(s)
print("ok")
