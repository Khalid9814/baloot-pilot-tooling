"""Record every main movement and invalidate release binding on outside merges."""
import json
from pathlib import Path
from plan_freeze import active, allowed


def observe(plan, state, main, merged, started, done, ancestors, identity):
    state=Path(state); marker=state/'plan-observed-main'
    old=marker.read_text().strip() if marker.exists() else plan['base'].split()[0]
    if old == main:
        return []
    commits=set(ancestors(old,main))
    seen=set(); violations=[]
    for pr in merged:
        sha=pr.get('merge_commit_sha')
        if sha in commits:
            seen.add(sha)
            sid=identity(pr['number'])
            s=next((s for s in plan['slices'] if s['slice_id']==sid),None)
            if active(plan,started,done) and not allowed(sid,s):
                violations.append(f'out-of-slot merge #{pr["number"]} invalidates audit binding; new re-audit required')
    if commits-seen and active(plan,started,done):
        violations.append('unmapped main movement during freeze: binding invalid, new re-audit required')
    if violations:
        (state/'audit-binding-invalid').write_text(json.dumps(dict(main=main,violations=violations))+'\n')
    marker.write_text(main+'\n')
    return violations
