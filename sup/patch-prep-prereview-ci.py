# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import shutil, time
p = "/home/khalid/work/baloot-autopilot3/prep.sh"
s = open(p).read()
shutil.copy(p, p.replace("prep.sh", f"bak-prep.sh.73.{int(time.time())}"))
anchor = '  rm -f "$W/review.out"\n  # Owner 2026-10-30: sensitive PRs are reviewed by gpt-6.1-sol'
assert s.count(anchor) == 1, s.count(anchor)
add = ('  # Lesson 73 (#1686: 32 rounds; pre-review blocked on "GitHub CI job skipped" for a DRAFT): CI of a draft cannot exist yet.\n'
       '  { echo; echo "PRE-REVIEW SCOPE (pilot rule, lesson 73): this PR is a DRAFT; GitHub heavy jobs skip on drafts, so missing or skipped"\n'
       '    echo "GitHub CI results are expected here and are NOT a finding. The merge slot marks the PR ready at its turn and the merge gate"\n'
       '    echo "requires every required check green on the exact head before merge. Judge only what you can verify locally: code, focused tests,"\n'
       '    echo "scope, body evidence of the commands that were run."\n'
       '    [ -e "$S/github-ci-only-$pr" ] && echo "This PR runs under the owner CI-cost exception (github-ci-only): heavy LOCAL commands are not required either."\n'
       '  } >> "$W/review.md"\n')
s = s.replace(anchor, add + anchor)
open(p, "w").write(s)
print("ok")
