"""Plan chooser publication; explicit call-time context preserves public dependency seams."""


def capture_source(_module_context, /):
    if _module_context['current_source']:
        for key, value in _module_context['alerts'].items():
            if key not in _module_context['source_start'] or _module_context['source_start'][key] != value:
                _module_context['sources'][key] = _module_context['current_source']


def publish(_module_context, /, final):
    from .notification_publication import commit_publication,recover_publication
    recover_publication(_module_context['W'])
    _module_context['capture_source']()
    if final:
        from .owner_operations import collect
        owner_alerts, owner_incidents = collect(
            _module_context['S'], _module_context['now'], _module_context
        )
        _module_context['alerts'].update(owner_alerts)
        _module_context['incidents'].update(owner_incidents)
    observed=dict(_module_context['alerts'])
    for key,value in list(observed.items()):
        if not isinstance(value,(tuple,list)) or len(value)!=2 or value[0] not in ('WARN','CRIT') or not isinstance(value[1],str):
            observed[key]=('CRIT','malformed detector alert: '+str(key))
    sf = _module_context['W'] + "/state.json"
    try:  # deep review 2026-11-08: a truncated state file must not stop the watchdog forever
        state = _module_context['json'].loads(_module_context['Path'](sf).read_text()) if _module_context['os'].path.exists(sf) else {}
    except (OSError, ValueError):
        state = None
    if not isinstance(state, dict):
        _module_context['alerts']['watchdog-state'] = observed['watchdog-state'] = ('CRIT', 'watchdog state.json is unreadable or not an object; dedup state reset')
        state = {}
    for key, row in list(state.items()):
        try:
            if not isinstance(row, dict) or row.get('sev') not in ('WARN', 'CRIT') or not isinstance(row.get('msg'), str):
                raise ValueError('invalid alert record')
            if row.get('ack_binding') is not None and not isinstance(row['ack_binding'],dict):raise ValueError('invalid ACK binding')
            if 'incident' in row and not isinstance(row['incident'],dict):raise ValueError('invalid incident binding')
            stamp = _module_context['parse'](row['sent'])
            if stamp > _module_context['now']:
                raise ValueError('future delivery timestamp')
        except (ValueError, KeyError, TypeError):
            _module_context['alerts']['watchdog-state'] = observed['watchdog-state'] = ('CRIT', 'watchdog saved alert record is malformed; invalid dedup record discarded')
            del state[key]
    carried = set()
    for key, row in state.items():
        source = row.get('source')
        # Old untagged incidents are conservatively retained during any failed
        # source observation. New records always carry their detector owner.
        unknown = (_module_context['outcomes'].get(source) != 'healthy' if source else
                   (not final or any(v != 'healthy' for v in _module_context['outcomes'].values())))
        if key not in observed and (unknown or key in _module_context['inhibited_keys']):
            observed[key] = (row['sev'], row['msg'])
            carried.add(key)
            if row.get('incident'):
                _module_context['incidents'][key] = row['incident']
    cool = {"WARN": 180, "CRIT": 60}
    outbox, new_state = [], {} if final else dict(state)
    acks = {}
    try:
        for ln in open(_module_context['S'] + "/ALERTS.ack"):
            parts = ln.split(None, 3)
            if len(parts) >= 3 and len(parts[1])<12 and parts[1].isdigit() and int(parts[1]) > _module_context['now'].timestamp():
                acks[parts[0]] = parts
    except OSError:
        pass
    for key, (sev, msg) in observed.items():
        prev = state.get(key)
        if key in carried:
            new_state[key] = dict(prev)
            continue
        last = _module_context['parse'](prev["sent"]) if prev else None
        cycling=key.startswith('cycling-'); match=_module_context['re'].search(r': rounds (\d+)/(\d+)',msg)
        incident=_module_context['incidents'].get(key,dict(round=int(match[1]),limit=int(match[2])) if match else {})
        a=acks.get(key); binding=prev.get('ack_binding') if prev else None; suppressed=False
        if a:
            identity=' '.join(a)
            if not binding or binding.get('identity')!=identity:
                binding=dict(identity=identity,incident=prev.get('incident') if prev else None,sev=prev.get('sev') if prev else None)
            round_ack=_module_context['re'].search(r'\brounds=(\d+)\b',' '.join(a[2:]))
            suppressed=bool(prev and binding.get('sev')==sev and binding.get('incident')==incident and (not cycling or
                (round_ack and len(round_ack[1])<12 and incident.get('round') is not None and incident['round']<=int(round_ack[1]))))
            if suppressed:observed[key]=(sev,'[ACK '+' '.join(a[2:])+'] '+msg)
        changed=bool(prev and prev.get('incident')!=incident)
        if not suppressed and (prev is None or (_module_context['mins'](last)>=cool[sev] and not key.startswith('held-esc-')) or prev['sev']!=sev or changed):
            outbox.append(f"{'CRITICAL' if sev == 'CRIT' else 'WARNING'}: {msg}")
            new_state[key]=dict(sev=sev,sent=_module_context['now'].strftime('%Y-%m-%dT%H:%M:%SZ'),msg=msg,incident=incident)
            with open(_module_context['S'] + "/ALERTS.log", "a") as f:
                f.write(f"{_module_context['now'].strftime('%Y-%m-%dT%H:%M:%SZ')} {sev} {key} {msg}\n")
            with open(_module_context['A'] + "/baloot-log.txt", "a") as f:
                f.write(f"{_module_context['now'].strftime('%Y-%m-%dT%H:%M:%SZ')} [watchdog] {sev} {msg}\n")
        else:new_state[key]=dict(prev) if prev else {}
        new_state[key]['source'] = _module_context['sources'].get(key, prev.get('source') if prev else 'watchdog-publication')
        if binding:new_state[key]['ack_binding']=binding
    for key in state:
        if final and key not in observed:
            with open(_module_context['S'] + "/ALERTS.log", "a") as f:
                f.write(f"{_module_context['now'].strftime('%Y-%m-%dT%H:%M:%SZ')} RESOLVED {key}\n")
    commit_publication(_module_context['W'],outbox,new_state)
    with open(_module_context['S'] + "/ALERTS.open", "w") as f:
        for key, (sev, msg) in sorted(observed.items()):
            f.write(f"{sev} {key}: {msg}\n")
