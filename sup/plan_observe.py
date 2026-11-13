"""Record every main movement and invalidate release binding on outside merges."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json
from pathlib import Path
from plan_freeze import active, allowed
from plan_errors import Fatal


def observe(plan, state, main, merged, started, done, ancestors, identity):
    state=Path(state); marker=state/'plan-observed-main'
    old=marker.read_text().strip() if marker.exists() else plan['base'].split()[0]
    if old == main:
        return []
    commits=set(ancestors(old,main))
    seen=set(); violations=[]
    frozen=active(plan,started,done)
    for pr in merged:
        sha=pr.get('merge_commit_sha')
        if sha in commits:
            seen.add(sha)
            # Lesson 334 (#1723): a merged PR that maps to no plan slice (a pre-plan queue task such as
            # MOVE-ID-SPLIT-1D-A) made identity() raise, so the marker never advanced and observe failed on
            # every tick forever. Slice identity only matters during the freeze; there, an unmapped merge is
            # an out-of-slot merge (fail closed). Outside the freeze the movement is simply recorded.
            if not frozen:
                continue
            try:
                sid=identity(pr['number'])
            except (ValueError, KeyError, Fatal):
                sid=None
            s=next((s for s in plan['slices'] if s['slice_id']==sid),None) if sid else None
            if sid is None or not allowed(sid,s):
                violations.append(f'out-of-slot merge #{pr["number"]} invalidates audit binding; new re-audit required')
    if commits-seen and frozen:
        violations.append('unmapped main movement during freeze: binding invalid, new re-audit required')
    if violations:
        (state/'audit-binding-invalid').write_text(json.dumps(dict(main=main,violations=violations))+'\n')
    marker.write_text(main+'\n')
    return violations
