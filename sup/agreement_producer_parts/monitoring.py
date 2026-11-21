"""Per-slice waits and stable health messages; diagnostics remain in state."""


def observe_wait(_module_context, /, state, report, now):
    import math
    import errno
    from repair_lifecycle.records import read
    now=_module_context['time'].time() if now is None else now
    path=_module_context['Path'](state)/'agreement-wait.json'
    try:
        raw=read(path,65536,missing=None)
    except OSError as error:
        if error.errno==errno.ELOOP:raise ValueError('agreement telemetry symlink refused: '+path.name) from error
        raise
    try:previous={} if raw is None else _module_context['json'].loads(raw)
    except RecursionError as error:raise ValueError('agreement telemetry JSON nesting exceeds limit') from error
    if not isinstance(previous,dict):raise ValueError('agreement wait record must be one object')
    old=previous.get('waits',{previous.get('slice_id'):previous} if previous else {})
    if (not isinstance(old,dict) or any(not isinstance(sid,str) or not isinstance(row,dict)
            or type(row.get('since')) not in (int,float) or not -1e12<row['since']<1e12 or not math.isfinite(row['since'])
            for sid,row in old.items())):raise ValueError('agreement wait inventory is malformed')
    requests=report.get('ready_blockers',[])+[r for r in report.get('packet_requests',[])
                                                if r.get('request') in ('AGREEMENT','WRITE','AMEND')]
    rows={}
    for item in requests:
        sid=item['slice_id'];stage=item.get('reason_code',item['request'])
        prior=old.get(sid,{})
        since=prior.get('since',now) if prior.get('stage',prior.get('request'))==stage else now
        rows[sid]=dict(slice_id=sid,stage=stage,request=item['request'],since=since,observed=now,
                       details=item.get('details',item.get('why','')))
    if rows:_module_context['atomic_json'](path,dict(version=2,waits=rows))
    else:path.unlink(missing_ok=True)


def wait_alerts(_module_context, /, state, now):
    import math
    import errno
    from repair_lifecycle.records import read
    now=_module_context['time'].time() if now is None else now
    state=_module_context['Path'](state);alerts={}
    def optional(path):
        try:
            raw=read(path,65536,missing=None)
            if raw is None:return None
            saved=_module_context['json'].loads(raw)
            if not isinstance(saved,dict):raise ValueError('telemetry record must be one object')
            return saved
        except OSError as error:
            if error.errno==errno.ELOOP:raise ValueError('agreement telemetry symlink refused: '+path.name) from error
            raise
        except RecursionError as error:raise ValueError('agreement telemetry JSON nesting exceeds limit') from error
    try:
        saved=optional(state/'agreement-wait.json')
        if saved is not None:
            rows=saved.get('waits',{saved.get('slice_id'):saved})
            if (not isinstance(rows,dict) or any(not isinstance(sid,str) or not isinstance(row,dict)
                    or type(row.get('since')) not in (int,float) or not -1e12<row['since']<1e12 or not math.isfinite(row['since'])
                    for sid,row in rows.items())):raise ValueError('agreement wait inventory is malformed')
            late=[row for row in rows.values() if now-row['since']>30*60]
            if late:
                # No minute counter or transient scratch path in wake identity.
                message='; '.join(row['slice_id']+' pending '+row.get('stage','AGREEMENT')+' >30 min'
                                  for row in sorted(late,key=lambda row:row['slice_id']))
                alerts['agreement-wait']=('WARN',message)
        failure=optional(state/'agreement-producer-alert.json')
        if failure is not None:
            if not isinstance(failure.get('reason'),str):raise ValueError('producer health reason is malformed')
            alerts['agreement-producer']=('WARN',failure['reason'])
    except (OSError,ValueError,KeyError,TypeError) as error:
        alerts['agreement-producer']=('WARN','agreement telemetry unreadable: '+type(error).__name__)
    return alerts
