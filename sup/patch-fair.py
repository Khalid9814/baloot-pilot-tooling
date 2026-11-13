# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
A = '/home/khalid/work/baloot-autopilot3/'
# 1) prep.sh: fair order
p = A + 'prep.sh'; s = open(p).read()
old = '''CANDS=$(gh pr list -R "$R" --state open --limit 200 --label autopilot:needs-fix --json number,labels --jq 'sort_by([((.labels | map(.name) | index("autopilot:first")) == null), .number]) | .[].number' | tr '\\n' ' ')'''
assert s.count(old) == 1, 'prep'
new = '''# Lesson 36 (fair order): autopilot:first first, then the longest-waiting PR (oldest central last-claim stamp); see sup/fair-order.sh.
CANDS=$(gh pr list -R "$R" --state open --limit 200 --label autopilot:needs-fix --json number,labels --jq '.[] | "\\(.number) \\(if ((.labels | map(.name) | index("autopilot:first")) == null) then 0 else 1 end)"' | S="$S" bash "$D/sup/fair-order.sh")'''
s = s.replace(old, new); open(p, 'w').write(s)
# 2) claim.sh: stamp on successful claim
p = A + 'sup/claim.sh'; s = open(p).read()
old = '''echo "$host $pid" > "$L/holder"; exit 0; fi'''
assert s.count(old) == 1, 'claim'
s = s.replace(old, '''echo "$host $pid" > "$L/holder"; date +%s > "$S/lastclaim-$pr.tmp" && mv "$S/lastclaim-$pr.tmp" "$S/lastclaim-$pr"; exit 0; fi''')
open(p, 'w').write(s)
# 3) cmdlink.sh: sync lastclaim-* to sknana
p = '/home/khalid/work/codex-tasks/sknana-tools/cmdlink.sh'; s = open(p).read()
n = s.count('github-ci-only-* squash-* 2>/dev/null')
assert n == 2, 'cmdlink %d' % n
s = s.replace('github-ci-only-* squash-* 2>/dev/null', 'github-ci-only-* squash-* lastclaim-* 2>/dev/null')
open(p, 'w').write(s)
print('ok')
