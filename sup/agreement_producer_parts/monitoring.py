"""Plan chooser monitoring; explicit call-time context preserves public dependency seams."""


def observe_wait(_module_context, /, state, report, now):
    now = _module_context['time'].time() if now is None else now; path = _module_context['Path'](state)/'agreement-wait.json'
    requests = report.get('packet_requests', [])
    first = report.get('first_executable') if report.get('result') == 'AGREEMENT_REPORT' else requests[0] if requests else None
    # Chooser requests precede any ADMIT in plan order; it stops at ADMIT.
    waiting = first and first.get('request') == 'AGREEMENT'
    if waiting:
        previous = _module_context['json'].loads(path.read_text()) if path.exists() else {}
        since = previous.get('since', now) if previous.get('slice_id') == first['slice_id'] else now
        _module_context['atomic_json'](path, dict(slice_id=first['slice_id'], since=since, observed=now))
    else:
        path.unlink(missing_ok=True)


def wait_alerts(_module_context, /, state, now):
    now = _module_context['time'].time() if now is None else now; state = _module_context['Path'](state); alerts = {}
    try:
        path = state/'agreement-wait.json'
        if path.exists():
            row = _module_context['json'].loads(path.read_text())
            if now-row['since'] > 30*60:
                alerts['agreement-wait'] = ('WARN', f"{row['slice_id']} first executable slice waiting on AGREEMENT for {int((now-row['since'])/60)} min")
        failure = state/'agreement-producer-alert.json'
        if failure.exists(): alerts['agreement-producer'] = ('WARN', _module_context['json'].loads(failure.read_text())['reason'])
    except (OSError, ValueError, KeyError, TypeError) as error:
        alerts['agreement-producer'] = ('WARN', 'agreement telemetry unreadable: '+str(error))
    return alerts
