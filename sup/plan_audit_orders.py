"""Pure on-demand audit mini-replan proposals. Never edits/installs a plan."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import copy


def census_orders(order,children):
    if len(children)>999:raise ValueError('census order subdivision exhausted')
    return [dict(s,order=order+(k+1)/1000) for k,s in enumerate(children)]


def audit_loop(plan,round_,fixes):
    if round_ not in (2,3,4):raise ValueError('expected successor of audit round 1..3')
    if round_==4:return [dict(slice_id='OWN-LR130-LOOP-ESCALATION',kind='OWNER',order=max(s['order'] for s in plan['slices'])+0.0001)]
    if not 1<=len(fixes)<=99:raise ValueError('audit round needs 1..99 planned fixes')
    previous='LR130-REAUDIT' if round_==2 else 'LR130-REAUDIT-'+str(round_-1)
    order=next(s['order'] for s in plan['slices'] if s['slice_id']==previous)+round_/1000+0.0001
    remediate='LR130-REMEDIATE-'+str(round_)
    items=[dict(slice_id=remediate,kind='CHECK',order=order)]
    items += [dict(s,order=order+(k+1)/1000000,generated_by=remediate) for k,s in enumerate(fixes)]
    items += [dict(slice_id='LR130-REAUDIT-'+str(round_),kind='CHECK',order=order+0.0001)]
    assert all(order<s['order']<items[-1]['order'] for s in items[1:-1])
    return items


def after_loop(plan,items):
    result=copy.deepcopy(plan);maximum=max(s['order'] for s in items)
    old_go=next(s['order'] for s in result['slices'] if s['slice_id']=='LR106-GO-PACKET')
    old_evidence=next((s['order'] for s in result['slices'] if s['slice_id']=='LR130-EVIDENCE'),old_go)
    successors=[s for s in items if s['slice_id'].startswith('LR130-REAUDIT-')]
    if successors:
        final=max(successors,key=lambda s:s['order'])['slice_id']
        superseded={s['slice_id'] for s in result['slices']
                    if s['slice_id']=='LR130-REAUDIT' or s['slice_id'].startswith('LR130-REAUDIT-')}
        # Release edges follow the new last audit; historical audit/fix edges
        # retain their meaning. Reordering alone cannot satisfy a prerequisite.
        for s in result['slices']:
            if s['order']<old_evidence:continue
            for field in ('depends_on','depends_on_resolved','branch_only_dependencies'):
                if field in s:
                    s[field]=list(dict.fromkeys(final if dep in superseded else dep for dep in s[field]))
            if 'dependency_kinds' in s:
                s['dependency_kinds']={final if dep in superseded else dep:kind
                                       for dep,kind in s['dependency_kinds'].items()}
    later=sorted([s for s in result['slices'] if s['order']>old_go],key=lambda s:s['order'])
    for s in result['slices']:
        if s['slice_id']=='LR130-EVIDENCE':s['order']=maximum+0.5
        if s['slice_id']=='LR106-GO-PACKET':s['order']=maximum+1
    for k,s in enumerate(later):s['order']=maximum+2+k
    result['slices']+=copy.deepcopy(items);return result
