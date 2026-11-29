"""Plan chooser recovery; explicit call-time context preserves public dependency seams."""


def recovery_start_marker(_module_context, /, state):
    """Use the pinned install receipt; unlanded callers retain first submission."""
    generation = _module_context['os'].environ.get('AP3_LANDED_GENERATION')
    deployment = _module_context['os'].environ.get('AP3_DEPLOYMENT')
    if generation or deployment:
        if not deployment or not _module_context['re'].fullmatch('[0-9a-f]{64}', generation or ''):
            raise ValueError('invalid recovery install marker identity')
        return _module_context['Path'](deployment)/'receipts'/(generation+'.json'), 'landed_at'
    return _module_context['Path'](state)/'health-recovery-submitted.json', 'submitted_at'


def recovery_submitted(_module_context, /, state):
    path, field = _module_context['recovery_start_marker'](state)
    if field == 'submitted_at' and not path.exists() and not path.is_symlink():
        from pr_lifecycle import save
        save(path, {field: _module_context['time'].time()}, durable=True)


def recovery_unobserved(_module_context, /, state, now):
    try:
        path, field = _module_context['recovery_start_marker'](state)
        if not path.exists() and not path.is_symlink():
            raise ValueError('missing recovery startup marker')
        from repair_lifecycle.records import read
        from decision_inventory import _unique_json_object
        limit = 64 if field == 'submitted_at' else 4 * 1024 * 1024
        raw = read(path, limit)
        if raw is None:
            raise ValueError('missing recovery startup marker')
        record = _module_context['json'].loads(raw.decode('utf-8'),
                                               object_pairs_hook=_unique_json_object)
        if not isinstance(record, dict):
            raise ValueError('invalid recovery startup marker')
        started = record[field]
        if (type(started) not in (int, float) or not 0 < started <= now or
                not _module_context['math'].isfinite(started)):
            raise ValueError('invalid recovery startup timestamp')
        severity = 'WARN' if now-started < _module_context['RECOVERY_STARTUP_GRACE_S'] else 'CRIT'
        return severity, 'recovery not yet observed; local enforcement checks continue'
    except (OSError, ValueError, KeyError, TypeError, RecursionError, ImportError):
        return 'CRIT', 'recovery not yet observed; startup marker missing or unreadable; local enforcement checks continue'
