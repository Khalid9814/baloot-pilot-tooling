"""Plan chooser publication; explicit call-time context preserves public dependency seams."""


def write_handoff(_module_context, /, directory, admitted, env):
    """Copy the admitted packet unchanged; publish chosen-item only after the packet."""
    directory = _module_context['Path'](directory)
    if not directory.is_dir():
        raise _module_context['Fatal']('handoff directory is missing')
    sid = admitted['slice_id']
    if not _module_context['re'].fullmatch(_module_context['ID'], sid) or sid == 'NO_TASK':
        raise _module_context['Fatal']('invalid admitted slice id')
    packet = _module_context['Path'](admitted['packet'])
    data = packet.read_bytes()
    if env.packet_hash(packet) != admitted['packet_hash'] or packet.read_bytes() != data:
        raise _module_context['Fatal']('packet changed after admission')
    if admitted.get('agreement') is not None:
        from packet_agreement import sha
        context = env.agreement_context.get(sid)
        if not context or env.agreement is None or env.agreement(context[0], packet, context[1]) != admitted['agreement']:
            raise _module_context['Fatal']('agreement changed after admission')
        if sha(packet) != admitted['agreement']['packet_sha256']:
            raise _module_context['Fatal']('packet changed after agreement')
    from packet_receipt import problem as receipt_problem
    error=receipt_problem(env.state,admitted['packet_hash'],data.decode())
    if error:
        raise _module_context['Fatal']('pilot final-packet dry-run receipt missing or invalid at handoff: '+error)
    env.revalidate()  # agreement reads can be slow; check freshness after them
    title = admitted['title'].replace('\n', ' ').replace('\r', ' ')
    from agreement_sources import handoff_evidence
    evidence_bodies = handoff_evidence(data.decode('utf-8'))
    from plan_next_parts.pr_binding import admission, encode
    receipt = encode(admission(admitted, data))
    bodies = [('plan-admission.json', receipt), *evidence_bodies, ('task-packet.md', data), ('chosen-item.txt', f'{sid}\n{title}\n'.encode('utf-8'))]
    with env.publication():
        originals = {name: (directory/name).read_bytes() if (directory/name).exists() else None for name, _ in bodies}
        changed = []
        try:
            for name, body in bodies:
                fd, tmp = _module_context['tempfile'].mkstemp(prefix='.plan-handoff-', dir=directory)
                try:
                    with _module_context['os'].fdopen(fd, 'wb') as out:
                        out.write(body); out.flush(); _module_context['os'].fsync(out.fileno())
                    _module_context['os'].replace(tmp, directory/name)
                    changed.append(name)
                finally:
                    if _module_context['os'].path.exists(tmp): _module_context['os'].unlink(tmp)
        except BaseException:
            for name in reversed(changed):
                if originals[name] is None: (directory/name).unlink(missing_ok=True)
                else: (directory/name).write_bytes(originals[name])
            raise


def release_attempt(_module_context, /, env):
    if env is None or not env.acquired or env.locks is None:
        return
    from plan_locks import utc
    with env.locks.transaction():
        for path, sid, acquired in env.acquired:
            if not path.exists() or path.is_symlink(): continue
            row = _module_context['json'].loads(path.read_text())
            if not isinstance(row, dict):
                raise ValueError('attempt lock replaced by an unreadable record: '+str(path))
            # Never release an older or subsequently bound/replaced holder.
            if row.get('slice_id') == sid and row.get('acquired') == utc(acquired) and row.get('pr') is None:
                path.unlink()
    env.acquired = []


def publish_admission(_module_context, /, directory, admitted, env):
    directory = _module_context['Path'](directory) if directory else None
    from agreement_sources import packet_evidence
    names = ('task-packet.md', 'chosen-item.txt', 'plan-admission.json',
             *(_module_context['Path'](row['path']).name for row in packet_evidence(_module_context['Path'](admitted['packet']).read_text())))
    originals = {name: (directory/name).read_bytes() if (directory/name).exists() else None for name in names} if directory else {}
    from plan_next_parts.pr_binding import admission, encode, receipt_path, atomic
    receipt = encode(admission(admitted, _module_context['Path'](admitted['packet']).read_bytes()))
    target = receipt_path(env.state, admitted['slice_id'])
    try:
        if directory:
            _module_context['write_handoff'](directory, admitted, env)
        else:
            env.revalidate()
        # A failed durable history append must restore a published handoff as
        # well as releasing the exact attempt locks in main's finally block.
        with env.publication():
            if target.is_symlink(): raise ValueError('symlink admission record')
            previous_receipt = target.read_bytes() if target.exists() else None
            atomic(target, receipt)
            try:
                with (env.state/'plan-admissions.jsonl').open('a') as log:
                    _module_context['fcntl'].flock(log, _module_context['fcntl'].LOCK_EX)
                    offset = log.tell()
                    try:
                        log.write(_module_context['json'].dumps(dict(slice_id=admitted['slice_id'], utc=_module_context['time'].time()))+'\n')
                        log.flush(); _module_context['os'].fsync(log.fileno())
                    except BaseException:
                        log.seek(offset); log.truncate(); log.flush()
                        raise
            except BaseException:
                # Restore authority before the publication mutex is released.
                if previous_receipt is None: target.unlink(missing_ok=True)
                else: atomic(target, previous_receipt)
                raise
    except BaseException:
        if directory:
            for name, body in originals.items():
                if body is None: (directory/name).unlink(missing_ok=True)
                else: (directory/name).write_bytes(body)
        raise


def publish_action(_module_context, /, state, plan, out, input_identity):
    """Durable, deduplicated supervisor diagnostic; stdout stays NO_TASK."""
    path = _module_context['Path'](state)/'plan-next-action.json'
    actionable = out.get('result') in ('ERROR', 'NOT_EXECUTABLE') or any(out.get(key) for key in
        ('packet_requests', 'checks_ready', 'waiting_for_owner', 'completion_problems', 'lock_violations', 'lock_wait_total', 'ambiguous_completions'))
    actionable = actionable or any(any(word in item.get('reason', '') for word in ('lock acquisition refused', 'evidence unresolved', 'malformed', 'lock held:')) for item in out.get('skipped', []))
    actionable = actionable or any(r.startswith(('blocked lock:', 'lock maintenance unavailable:')) for r in out.get('lock_recovery', []))
    if not actionable:
        path.unlink(missing_ok=True)
        return
    identity = _module_context['hashlib'].sha256(_module_context['json'].dumps(dict(plan=plan.get('_source_sha256'), details=out), sort_keys=True).encode()).hexdigest()
    remedies = [f"{r['slice_id']}: {r['request']}: {r['why']}" for r in out.get('packet_requests', [])[:3]]
    remedies += [key+': '+_module_context['json'].dumps(out[key], ensure_ascii=False, sort_keys=True)[:300] for key in
                 ('checks_ready', 'waiting_for_owner', 'completion_problems', 'lock_violations', 'reason', 'reasons') if out.get(key)]
    reason = '; '.join(remedies) or _module_context['json'].dumps(out, ensure_ascii=False, sort_keys=True)
    payload = dict(identity=identity, input_sha256=input_identity, plan_sha256=plan.get('_source_sha256'), severity='CRIT', reason='plan-next action required: '+reason[:1400], details=out)
    raw = _module_context['json'].dumps(payload, ensure_ascii=False, sort_keys=True)+'\n'
    if path.is_file() and path.read_text() == raw:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = _module_context['tempfile'].mkstemp(prefix='.plan-action-', dir=path.parent)
    try:
        with _module_context['os'].fdopen(fd, 'w') as target:
            target.write(raw); target.flush(); _module_context['os'].fsync(target.fileno())
        _module_context['os'].replace(tmp, path)
    finally:
        if _module_context['os'].path.exists(tmp): _module_context['os'].unlink(tmp)
