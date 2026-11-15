"""Source-derived scope requests never use candidate packet bytes as authority."""
import re
from .contract import required,open_entries,encoded,sha
from .context import owner_constraint


def pending(slice_,provider,state):
    from agreement_producer_parts.task_context import _verified,measurement_source
    from plan_remedy import packet_path
    if not (required(slice_) or slice_.get('scope_measurement')):return None
    if provider is None:raise ValueError('scope measurement needs the current approved source provider')
    result=provider.git('rev-parse','origin/main^{commit}')
    base=result.stdout.strip()
    if result.returncode or not re.fullmatch('[0-9a-f]{40}',base):raise ValueError('scope request lacks trusted current base')
    row,plan,view=_verified(provider,slice_['slice_id'],base,pending=True)
    if row!=slice_:raise ValueError('scope request row differs from current verified source')
    if row.get('kind')!='PR' or row.get('status') not in ('TODO','QUEUED'):
        raise ValueError('scope request row is not executable')
    if row.get('packet_state') not in ('TO_WRITE','EXISTING','EXISTING_NEEDS_AMEND'):
        raise ValueError('scope request has invalid packet state')
    objective=row.get('objective')
    if not isinstance(objective,str) or not objective.strip() or '\n' in objective:
        raise ValueError('scope request lacks exact source objective')
    path=packet_path(state,row,{},allow_absent=True)
    constraint=owner_constraint(row,view)
    # A valid installed exact-base record needs a new chooser pass, not another
    # model call. Invalid existing scope was rejected during verified_row/apply.
    if row.get('scope_measurement',{}).get('base')==base or (not row.get('scope_measurement') and not required(row)):return None
    original,_,_,_=measurement_source(provider,row['slice_id'],base)
    open_entries(original)
    return dict(request='SCOPE_MEASUREMENT',packet=str(path),base=base,
                source_sha256=plan['_source_sha256'],effective_slice_sha256=sha(encoded(row)),
                owner_scope_sha256=sha(encoded(constraint)),
                why='Measure the verified source-plan open scope before packet preparation')


def dispatch(request,slice_,a,fd,run_child,log,load_allowed,*,plan):
    from .context import provider
    from .remedy import scan_packet,DispatchResult
    from plan_remedy import supervisor_wait
    try:
        current=pending(slice_,provider(plan,a),a.state)
    except (OSError,ValueError,KeyError,TypeError) as error:
        supervisor_wait(a.state,slice_,request,'Scope source request refused: '+str(error))
        log(a.root,slice_['slice_id'],'SCOPE_MEASUREMENT source refused '+str(error))
        return DispatchResult(False,0)
    fields=('request','packet','base','source_sha256','effective_slice_sha256','owner_scope_sha256')
    if current is None or any(request.get(k)!=current[k] for k in fields):
        log(a.root,slice_['slice_id'],'SCOPE_MEASUREMENT no longer current; rerun chooser')
        return DispatchResult(False,0)
    # scan_packet retains real host/reservation/load/fresh-capacity admission
    # and its durable outer/phase budgets. This request does not authorize writes.
    result=scan_packet(slice_,a,fd,run_child,log,load_allowed,plan=plan)
    return DispatchResult(False,0) if result is None else result  # Never fall through to packet work
