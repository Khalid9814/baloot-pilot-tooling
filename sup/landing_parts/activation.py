"""Landing activation; explicit call-time context preserves public dependency seams."""


def relocate(_module_context, /, source, target):
    libc=_module_context['ctypes'].CDLL('libc.so.6',use_errno=True)
    libc.renameat2.argtypes=[_module_context['ctypes'].c_int,_module_context['ctypes'].c_char_p,_module_context['ctypes'].c_int,_module_context['ctypes'].c_char_p,_module_context['ctypes'].c_uint]
    if libc.renameat2(-100,_module_context['os'].fsencode(source),-100,_module_context['os'].fsencode(target),1):
        raise OSError(_module_context['ctypes'].get_errno(),'retained relocation failed (no overwrite)',str(source))


def exchange(_module_context, /, left, right):
    libc=_module_context['ctypes'].CDLL('libc.so.6',use_errno=True)
    libc.renameat2.argtypes=[_module_context['ctypes'].c_int,_module_context['ctypes'].c_char_p,_module_context['ctypes'].c_int,_module_context['ctypes'].c_char_p,_module_context['ctypes'].c_uint]
    if libc.renameat2(-100,_module_context['os'].fsencode(left),-100,_module_context['os'].fsencode(right),2):
        raise OSError(_module_context['ctypes'].get_errno(),'atomic directory/symlink exchange failed')


def finish_bootstrap(_module_context, /, deployment, live, companion_aliases):
    previous=deployment/'bootstrap-previous'
    if companion_aliases and 'conductor' in companion_aliases:
        raise ValueError('mutable conductor must never become a readonly alias')
    if not live.is_symlink():
        _module_context['verify_runtime_device'](live,deployment)
        if not previous.is_symlink():previous.symlink_to(deployment/'current/baloot-autopilot3')
        _module_context['exchange'](live,previous)
    if live.resolve()!= (deployment/'current/baloot-autopilot3').resolve():raise ValueError('bootstrap alias differs')
    runtime=deployment/'runtime';runtime.mkdir(exist_ok=True)
    for name in _module_context['runtime_names'](previous):
        source=previous/name;target=runtime/name
        if source.exists():
            if target.exists():raise ValueError('bootstrap runtime destination already exists: '+name)
            target.parent.mkdir(parents=True,exist_ok=True)
            _module_context['os'].replace(source,target)
    for name,path in (companion_aliases or {}).items():
        alias=_module_context['Path'](path);target=deployment/'current/codex-tasks'/name
        if alias.is_symlink() and alias.resolve()==target.resolve():continue
        backup=deployment/'bootstrap-companions'/name;backup.parent.mkdir(exist_ok=True)
        if backup.is_symlink():
            if backup.readlink()!=target:raise ValueError('companion bootstrap exchange intent differs: '+name)
        elif backup.exists():raise ValueError('companion bootstrap backup already exists: '+name)
        else:backup.symlink_to(target)
        _module_context['exchange'](alias,backup)


def activate(_module_context, /, root, receipt, deployment, tree, base, head, evidence, sync_queue, bootstrap_live, companion_aliases, require_sync, superseded_sync):
    generations=deployment/'generations';generations.mkdir(parents=True,exist_ok=True)
    receipts=deployment/'receipts';receipts.mkdir(exist_ok=True)
    identity=_module_context['digest'](_module_context['encoded'](dict(commit=head,manifest=receipt['manifest_sha256'])))
    target=generations/identity
    if target.exists():
        if _module_context['inventory'](target)!=receipt['manifest']:raise ValueError('existing generation differs from verified manifest')
    else:
        temporary=_module_context['Path'](_module_context['tempfile'].mkdtemp(prefix='.install-',dir=generations))
        _module_context['shutil'].copytree(root,temporary,dirs_exist_ok=True)
        if _module_context['inventory'](temporary)!=receipt['manifest']:raise ValueError('installed generation differs from verified manifest')
        # Removing write bits closes accidental edit activation. Exec pins a
        # resolved generation, so swapping current cannot mix an active process.
        for p in temporary.rglob('*'):
            p.chmod(p.stat().st_mode & ~0o222)
        temporary.chmod(0o555)
        _module_context['os'].replace(temporary,target)
    if companion_aliases is None and (deployment/'current').is_symlink():
        old=(deployment/'current').resolve().name
        companion_aliases=_module_context['json'].loads((receipts/(old+'.json')).read_text()).get('companion_aliases',{})
    if superseded_sync is not None:
        if not require_sync or _module_context['json'].loads((deployment/'sync-required.json').read_text())!=superseded_sync:
            raise ValueError('outstanding sync changed before supersession')
        receipt['superseded_sync']=superseded_sync
        _module_context['save'](deployment/'sync-queue'/(superseded_sync['generation']+'-superseded-by-'+identity+'.json'),dict(requirement=superseded_sync,superseded_by=identity,commit=head))
    receipt.update(commit=head,previous=base,generation=identity,landed_at=_module_context['time'].time(),companion_aliases=companion_aliases or {})
    if evidence is not None:
        target_evidence=deployment/'qualification'/identity
        target_evidence.mkdir(parents=True,exist_ok=True)
        for name in ('selftest.log','e2e.log'):
            _module_context['shutil'].copy2(evidence/name,target_evidence/name)
        _module_context['shutil'].copy2(evidence/'private/e2e-report.json',target_evidence/'e2e-report.json')
    _module_context['save'](receipts/(identity+'.json'),receipt)
    # Journal before CAS: interruption cannot be mistaken for a qualified active
    # generation. check-landed refuses until current and tooling agree.
    sync_queue=sync_queue or deployment/'commands'
    _module_context['save'](deployment/'pending.json',dict(previous=base,commit=head,generation=identity,sync_queue=str(sync_queue),bootstrap_live=str(bootstrap_live) if bootstrap_live else None,companion_aliases=companion_aliases or {},require_sync=require_sync,previous_sync=superseded_sync))
    # Sync intent is durable before activation, so a crash cannot lose it.
    (deployment/'sync-queue').mkdir(exist_ok=True)
    _module_context['save'](deployment/'sync-queue'/(identity+'.json'),dict(command='ap3-sync',generation=identity,commit=head))
    if require_sync:_module_context['save'](deployment/'sync-required.json',dict(generation=identity,commit=head,queued_at=_module_context['time'].time()))
    _module_context['git'](tree,'update-ref','refs/heads/tooling',head,base)
    temporary=deployment/('.current-'+str(_module_context['os'].getpid()))
    temporary.symlink_to(_module_context['Path']('generations')/identity)
    _module_context['os'].replace(temporary,deployment/'current')
    if bootstrap_live:_module_context['finish_bootstrap'](deployment,bootstrap_live,companion_aliases)
    _module_context['verify_active'](deployment,head,allow_pending=True,allow_sync=True)
    # The worker may consume a visible command immediately. Lift only the
    # activation journal first; sync-required continues fencing pilot bodies.
    if require_sync:(deployment/'pending.json').unlink()
    _module_context['queue_sync'](sync_queue,identity)
    if not require_sync:(deployment/'pending.json').unlink()
    return identity


def recover_pending(_module_context, /, deployment, tree, head, live):
    path=deployment/'pending.json'
    row=_module_context['json'].loads(path.read_text())
    import re
    if not re.fullmatch('[0-9a-f]{64}',row.get('generation','')):raise ValueError('invalid interrupted generation identity')
    if row['commit']!=head:raise ValueError('pending landing belongs to another candidate commit')
    current=_module_context['git'](tree,'rev-parse','refs/heads/tooling')
    if current==row['previous']:
        # No ref promotion happened. Keep the qualified old generation active
        # and require a new qualification for a later attempt.
        _module_context['verify_active'](deployment,current,live,allow_pending=True,allow_sync=True)
        if (deployment/'sync-required.json').exists():
            requirement=_module_context['json'].loads((deployment/'sync-required.json').read_text())
            if requirement.get('generation')==row['generation']:
                if row.get('previous_sync'):_module_context['save'](deployment/'sync-required.json',row['previous_sync'])
                else:(deployment/'sync-required.json').unlink()
        path.unlink();return False
    if current!=head:raise ValueError('tooling moved beyond interrupted landing; manual reconciliation required')
    target=deployment/'generations'/row['generation']
    receipt=_module_context['json'].loads((deployment/'receipts'/(row['generation']+'.json')).read_text())
    if (receipt.get('commit')!=head or receipt.get('generation')!=row['generation'] or
        receipt.get('manifest_sha256')!=_module_context['digest'](_module_context['encoded'](receipt['manifest'])) or
        _module_context['digest'](_module_context['encoded'](dict(commit=head,manifest=receipt['manifest_sha256'])))!=row['generation'] or
        _module_context['inventory'](target)!=receipt['manifest']):raise ValueError('interrupted generation is corrupt')
    checks=receipt.get('checks',[])
    if len(checks)!=2 or {r['name'] for r in checks}!= {'selftest','e2e'} or any(r['rc']!=0 for r in checks):raise ValueError('interrupted generation lacks passing gates')
    if next(row for row in checks if row['name']=='e2e').get('report_sha256')!=_module_context['digest'](_module_context['encoded'](receipt['e2e'])):
        raise ValueError('landed E2E report differs from check hash')
    _module_context['validate_report'](receipt['e2e'],_module_context['BOOTSTRAP_EXPECTED'])
    temporary=deployment/('.current-recover-'+str(_module_context['os'].getpid()));temporary.symlink_to(_module_context['Path']('generations')/row['generation'])
    _module_context['os'].replace(temporary,deployment/'current')
    if row.get('bootstrap_live'):_module_context['finish_bootstrap'](deployment,_module_context['Path'](row['bootstrap_live']),row.get('companion_aliases'))
    _module_context['verify_active'](deployment,head,live,allow_pending=True,allow_sync=True)
    if row.get('require_sync'):path.unlink()
    _module_context['queue_sync'](_module_context['Path'](row['sync_queue']),row['generation'])
    if not row.get('require_sync'):path.unlink()
    return True


def wait_sync(_module_context, /, deployment, identity, queue, timeout):
    """Success requires delivered worker output AND its fenced runtime receipt."""
    from decision_inventory import _unique_json_object
    from repair_lifecycle.records import read
    from sync_result import success
    SYNC_RESULT_LIMIT = 1024 * 1024
    required=_module_context['json'].loads((deployment/'sync-required.json').read_text())
    if required['generation']!=identity:raise ValueError('CRIT sync requirement belongs to another generation')
    generation=deployment/'generations'/identity
    expected=_module_context['json'].loads((generation/'generation.json').read_text())['generation']
    output=queue/('ap3-land-'+identity+'.out')
    deadline=_module_context['time'].monotonic()+timeout
    while _module_context['time'].monotonic()<deadline:
        if output.is_file():
            rows=[_module_context['json'].loads(line[len('SYNC-RESULT: '):]) for line in output.read_text().splitlines() if line.startswith('SYNC-RESULT: ')]
            if len(rows)!=1:raise ValueError('CRIT queued ap3-sync has missing/duplicate result: '+str(output))
            row=rows[0]
            if not success(row,expected):
                raise ValueError('CRIT queued ap3-sync failed or mismatched: '+str(row.get('reason','invalid receipt'))+'; '+str(output))
            path=str(deployment/'runtime/baloot-state/sync-result.json')
            try:
                raw=read(path,SYNC_RESULT_LIMIT,missing='missing')
            except (OSError,ValueError,RecursionError) as error:
                if str(error)=='regular bounded repair record required: sync-result.json':
                    try:
                        info=_module_context['os'].stat(path,follow_symlinks=False)
                    except OSError:
                        info=None
                    if (info is not None and _module_context['stat'].S_ISREG(info.st_mode) and
                            info.st_size>SYNC_RESULT_LIMIT):
                        error=ValueError('repair record exceeds byte limit')
                raise ValueError('CRIT queued ap3-sync fenced runtime result unreadable: '+str(error)) from error
            if raw=='missing':
                raise ValueError('CRIT queued ap3-sync fenced runtime result missing: '+path)
            try:
                delivered=_module_context['json'].loads(raw.decode('utf-8'),object_pairs_hook=_unique_json_object)
                if not isinstance(delivered,dict):
                    raise ValueError('delivered result root must be an object')
            except (OSError,ValueError,RecursionError) as error:
                raise ValueError('CRIT queued ap3-sync fenced runtime result unreadable: '+str(error)) from error
            if delivered!=row:raise ValueError('CRIT queued ap3-sync output differs from fenced runtime result')
            _module_context['save'](deployment/'sync-queue'/(identity+'.json'),dict(command='ap3-sync',generation=identity,status='ok',result=row,output_sha256=_module_context['digest'](output.read_bytes())))
            (deployment/'sync-required.json').unlink()
            return row
        _module_context['time'].sleep(1)
    raise ValueError('CRIT queued ap3-sync timed out; pilot remains fenced: '+str(output))


def save(_module_context, /, path, row):
    tmp=path.with_name('.'+path.name+'.tmp')
    with tmp.open('wb') as f:
        f.write(_module_context['encoded'](row));f.flush();_module_context['os'].fsync(f.fileno())
    _module_context['os'].replace(tmp,path)
    fd=_module_context['os'].open(path.parent,_module_context['os'].O_RDONLY)
    try:_module_context['os'].fsync(fd)
    finally:_module_context['os'].close(fd)
