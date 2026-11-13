# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time, re
B = "/home/khalid/work/baloot-autopilot3/"
ts = int(time.time())
def patch(fn, old, new):
    p = B + fn; s = open(p).read()
    if not __import__("os").path.exists(p + f".bak-110.{ts}"): shutil.copy(p, p + f".bak-110.{ts}")
    assert s.count(old) == 1, (fn, s.count(old)); open(p, "w").write(s.replace(old, new))
# prep.sh: the per-path Dependabot loop is replaced by the one sync
patch("prep.sh", '''for _dp in ${fixpr:-} ${adopt:-}; do
  [ -e "$S/github-ci-only-$_dp" ] && continue
  if [ "$(gh pr view "$_dp" -R "$R" --json author --jq .author.login 2>/dev/null)" = "app/dependabot" ]; then
    echo "owner 2026-11-08 #1527 c6726573720 (Dependabot PRs)" > "$S/github-ci-only-$_dp" && log "PR #$_dp (Dependabot): GitHub-CI-only local gate per owner decision"
  fi
done
''', '''# Lesson 110: ONE decision point for the light gate (Dependabot, CI-cost task codes in PR titles) for every open PR.
bash "$D/sup/light-gate-sync.sh"
''')
# gate.sh: remove the lesson-109 per-path block; call the one sync instead
p = B + "gate.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-110.{ts}")
s2 = re.sub(r"  # Lesson 109 \(#1690.*?\n  fi\n(?=  if \[ -n \"\$_cp\" \] && \{ \[ \"\$_ciot\" = 1 \])",
            '''  # Lesson 110: numeric PRs get their light-gate marker from the ONE sync (sup/light-gate-sync.sh), whatever path is running.
  [[ "$_cp" =~ ^[0-9]+$ ]] && bash /home/khalid/work/baloot-autopilot3/sup/light-gate-sync.sh
''', s, flags=re.S)
assert s2 != s
open(p, "w").write(s2)
# baloot.sh: merge slot runs the sync before choosing
patch("baloot.sh", "# ---------- merge slot is free: take the next prepared draft",
      'bash "$D/sup/light-gate-sync.sh"  # lesson 110\n# ---------- merge slot is free: take the next prepared draft')
# selftest: invariant
p = B + "sup/selftest.sh"; s = open(p).read(); shutil.copy(p, p + f".bak-110.{ts}")
inv = '''# lesson 110: every open PR whose title carries a CI-cost task code has its light-gate marker (one decision point)
bash "$(dirname "$0")/light-gate-sync.sh"
_miss=""
for _c in $(ls "$S"/github-ci-only-task-* 2>/dev/null | sed 's/.*github-ci-only-task-//'); do
  for _n in $(gh pr list -R "$R" --state open --limit 200 --json number,title --jq ".[] | select(.title | contains(\\"($_c)\\")) | .number" 2>/dev/null); do
    [ -e "$S/github-ci-only-$_n" ] || _miss="$_miss $_n"
  done
done
[ -z "$_miss" ] && ok "light-gate markers present for every CI-cost PR" || bad "light-gate marker missing for PR(s):$_miss"
'''
m = re.search(r"\n# 8\. lesson", s)
assert m
s = s[:m.start()+1] + inv + s[m.start()+1:]
open(p, "w").write(s)
p = B + "rules/standing-lessons.md"; t = open(p).read()
t += '''
110. **(2026-11-09, owner «كم مره تتكرر نفس المشكلة لازم تعالج من جذورها!») One decision point per rule, never one copy per path.** The light-gate exception was decided in four places (task.md match in gate.sh, a Dependabot loop for the claimed PR in prep.sh, the 2-timeout writer, a title match added for fix rounds) and every new path (split slice, dedicated slot) missed it (#1690). Now sup/light-gate-sync.sh alone writes github-ci-only-<pr> for EVERY open PR that qualifies (Dependabot; a "(<TASK_CODE>)" title of a github-ci-only-task marker), run at the start of every prep tick, merge-slot tick and gate; all readers only check the PR marker; the selftest asserts the invariant. Same principle for any future rule: write the decision once, run it for all PRs, and test the invariant, instead of patching the path that just failed.
'''
open(p, "w").write(t)
print("ok")
