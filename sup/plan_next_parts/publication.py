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
    from plan_next_parts.action_report import actionable, semantic_identity, diagnostic_lines, severity
    if not actionable(out):
        path.unlink(missing_ok=True)
        return
    import hashlib
    result_raw=_module_context['json'].dumps(out,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()+b'\n'
    result_sha=hashlib.sha256(result_raw).hexdigest()
    artifact_dir=_module_context['Path'](state)/'plan-next-action-results'
    if artifact_dir.is_symlink():raise ValueError('symlink action result artifact directory')
    artifact_dir.mkdir(mode=0o700,parents=True,exist_ok=True)
    artifact=artifact_dir/(result_sha+'.json')
    if artifact.exists():
        if artifact.is_symlink() or not artifact.is_file() or artifact.read_bytes()!=result_raw:
            raise ValueError('retained action result digest path differs')
    else:
        fd,tmp=_module_context['tempfile'].mkstemp(prefix='.plan-result-',dir=artifact_dir)
        try:
            with _module_context['os'].fdopen(fd,'wb') as target:
                target.write(result_raw);target.flush();_module_context['os'].fsync(target.fileno())
            try:_module_context['os'].link(tmp,artifact)
            except FileExistsError:
                if artifact.is_symlink() or not artifact.is_file() or artifact.read_bytes()!=result_raw:
                    raise ValueError('concurrent action result digest path differs')
        finally:
            if _module_context['os'].path.exists(tmp):_module_context['os'].unlink(tmp)
    directory_fd=_module_context['os'].open(artifact_dir,_module_context['os'].O_RDONLY|_module_context['os'].O_DIRECTORY)
    try:_module_context['os'].fsync(directory_fd)
    finally:_module_context['os'].close(directory_fd)
    result_ref='plan-next-action-results/'+result_sha+'.json'
    identity = semantic_identity(plan, out, input_identity)
    remedies = diagnostic_lines(out)
    reason = '; '.join(remedies) or 'result='+str(out.get('result','UNKNOWN'))
    slice_info=out.get('slice')
    summary=dict(result=out.get('result','UNKNOWN'),slice_id=slice_info.get('slice_id') if isinstance(slice_info,dict) else None,
        ready_blockers=len(out.get('ready_blockers',[])) if isinstance(out.get('ready_blockers',[]),list) else 0,
        packet_requests=len(out.get('packet_requests',[])) if isinstance(out.get('packet_requests',[]),list) else 0,
        diagnostic_lines=len(remedies))
    payload = dict(identity=identity,input_sha256=input_identity,result_sha256=result_sha,
        result_bytes=len(result_raw),result_path=result_ref,plan_sha256=plan.get('_source_sha256'),
        severity=severity(out),reason='plan-next action required: '+reason[:1150]+f'; details: {result_ref} sha256={result_sha}',
        details=summary)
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
