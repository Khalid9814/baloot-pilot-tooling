"""Plan chooser observations; explicit call-time context preserves public dependency seams."""


def blocker_alerts(_module_context, /, state, now):
    path = _module_context['Path'](state)/'merge-blockers.json'
    if not path.exists():
        return {}
    try:
        from repair_lifecycle.records import read
        from merge_slot import _unique_blocker_keys, _validate_blockers
        raw = read(path, 1048576, missing=None)
        if raw is None:
            return {}
        text = raw.decode('utf-8')
        stages = _module_context['json'].loads(text, object_pairs_hook=_unique_blocker_keys)
        stages = _validate_blockers(stages)
        alerts = {}
        for stage, rows in stages.items():
            for row in rows:
                age = now-row['first_seen']
                stale = now-row['last_seen'] > 1200
                if age < 300 and not stale:
                    continue
                status = 'unknown (observation stale)' if stale else row['status']
                severity = 'CRIT' if age >= 900 and row['status'] != 'inhibited' else 'WARN'
                key = f"merge-blocker-{stage}-{row.get('pr') or 'queue'}"
                alerts[key] = (severity, f"merge {stage} pr={row.get('pr')} head={row.get('head')}: "
                    f"{row['reason_code']}; dependency={row['dependency']}; {status}; "
                    f"first_seen={row['first_seen']}; last_seen={row['last_seen']}; {row.get('detail','')[:300]}")
        return alerts
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {'merge-blockers': ('CRIT', 'merge blocker observation unreadable: '+str(error)[:160])}


def recovery_alerts(_module_context, /, state, now):
    """Separate service budget: recovery may read GitHub and mutate custody."""
    from isolation_escalations import reconcile
    from primary_evidence import reconcile as primary_reconcile
    alerts = reconcile(_module_context['Path'](state), now)
    alerts.update(primary_reconcile(_module_context['Path'](state), now))
    return alerts


def cached_observation(_module_context, /, state, source, reader, now):
    """Only a complete positive observation replaces this source's incidents."""
    from pr_lifecycle import save
    root = _module_context['Path'](state)/'health-observations'; root.mkdir(exist_ok=True)
    path = root/(source+'.json')
    rows = reader()
    save(path, dict(outcome='healthy' if not rows else 'alert', observed=now, alerts=rows), durable=True)
    return rows


def previous_observation(_module_context, /, state, source):
    path = _module_context['Path'](state)/'health-observations'/(source+'.json')
    if not path.exists():
        return {}
    try:
        row = _module_context['json'].loads(path.read_text())
        rows = row['alerts']
        if not isinstance(rows, dict) or any(not isinstance(v, (tuple, list)) or len(v) != 2 or
                v[0] not in ('WARN', 'CRIT') or not isinstance(v[1], str) for v in rows.values()):
            raise ValueError('malformed saved observation')
        return rows
    except (OSError,ValueError,KeyError,TypeError):
        return {'health-observation-state-'+source: ('CRIT','saved health observation unreadable: '+source)}
