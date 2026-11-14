"""Landing custody; explicit call-time context preserves public dependency seams."""


def verify_active(_module_context, /, deployment, tooling, live, allow_pending, check_aliases, allow_sync):
    if (deployment/'pending.json').exists() and not allow_pending:
        raise ValueError('interrupted landing transaction; supervisor must reconcile before execution')
    if (deployment/'sync-required.json').exists() and not allow_sync:
        raise ValueError('CRIT landing sync unverified; supervisor must reconcile queued ap3-sync before pilot execution')
    current=deployment/'current'
    if not current.is_symlink():raise ValueError('live generation is not an atomic current symlink; supervisor bootstrap required')
    generation=current.resolve(strict=True)
    if generation.parent!=deployment/'generations':raise ValueError('live generation escapes generation store')
    receipt=_module_context['json'].loads((deployment/'receipts'/(generation.name+'.json')).read_text())
    if receipt.get('schema')!=_module_context['SCHEMA'] or receipt.get('manifest_sha256')!=_module_context['digest'](_module_context['encoded'](receipt['manifest'])):
        raise ValueError('invalid landed generation receipt')
    if (receipt.get('generation')!=generation.name or
        _module_context['digest'](_module_context['encoded'](dict(commit=receipt['commit'],manifest=receipt['manifest_sha256'])))!=generation.name):
        raise ValueError('landed generation identity differs from receipt')
    checks=receipt.get('checks',[])
    if len(checks)!=2 or {row['name'] for row in checks}!= {'selftest','e2e'} or any(row['rc']!=0 for row in checks):
        raise ValueError('landed generation lacks both passing gates')
    if next(row for row in checks if row['name']=='e2e').get('report_sha256')!=_module_context['digest'](_module_context['encoded'](receipt['e2e'])):
        raise ValueError('landed E2E report differs from check hash')
    if receipt['commit']!=tooling:raise ValueError('live generation != tooling HEAD')
    if _module_context['inventory'](generation)!=receipt['manifest']:raise ValueError('live tree has uncommitted or unverified changes')
    # This policy is included in the verified immutable generation inventory.
    # A newer candidate may remove seams without rewriting old attestations.
    policy=_module_context['checked_policy'](_module_context['json'].loads((generation/'baloot-autopilot3/sup/tests/e2e/expected-failures.json').read_text()))
    _module_context['validate_report'](receipt['e2e'],policy)
    if live is not None and (not _module_context['Path'](live).is_symlink() or _module_context['Path'](live).resolve()!=generation/'baloot-autopilot3'):
        raise ValueError('live pilot is not the landed generation alias')
    for name,path in (receipt.get('companion_aliases',{}) if check_aliases else {}).items():
        alias=_module_context['Path'](path)
        if not alias.is_symlink() or alias.resolve()!=generation/'codex-tasks'/name:
            raise ValueError('live companion is not the landed generation alias: '+name)
    return generation


def queue_sync(_module_context, /, queue, identity):
    queue.mkdir(parents=True,exist_ok=True)
    target=queue/('ap3-land-'+identity+'.cmd')
    temporary=queue/('.ap3-land-'+identity+'.tmp')
    with temporary.open('wb') as out:
        out.write(b'ap3-sync\n');out.flush();_module_context['os'].fsync(out.fileno())
    _module_context['os'].replace(temporary,target)


def mutable_member(_module_context, /, path):
    return any(part.endswith(('.pid','.lock','.log','.rlock','.mutex')) or
               '.lock.' in part or part.endswith('.state.json') or part in ('baloot-state','baloot-runs','.locks')
               for part in path.parts)


def issue(_module_context, /, kind, path, why, remedy):
    return dict(class_=kind,path=str(path),why=why,remedy=remedy)


def companion_class(_module_context, /, relative):
    """Code is the default, including dot directories and node_modules.

    Only reviewed historical evidence, backups, and derived bytecode are archives.
    Unknown mutable members refuse rather than being silently dropped.
    """
    name=relative.as_posix()
    if any(name==p or name.startswith(p+'/') for p in _module_context['COMPANION_RUNTIME']):return 'runtime'
    if any(name==p or name.startswith(p+'/') for p in _module_context['ARCHIVE_TREES']):return 'archive'
    if any('.bak' in p or p.startswith('bak-') or p=='__pycache__' for p in relative.parts):return 'archive'
    if relative.suffix=='.pyc':return 'archive'
    return 'code'


def walk_members(_module_context, /, root, errors):
    """Unlike rglob, surface unreadable subdirectories as inventory failures."""
    result=[]
    for directory,dirs,files in _module_context['os'].walk(root,onerror=errors.append):
        for name in sorted(dirs+files):
            path=_module_context['Path'](directory)/name;result.append(path)
            if name in dirs and path.is_symlink():
                errors.append(ValueError('inventory directory symlink: '+str(path)))
    return sorted(result)


def held_lock_inodes(_module_context, /):
    locks=set()
    for line in _module_context['Path']('/proc/locks').read_text().splitlines():
        match=_module_context['re'].search(r'\b([0-9a-fA-F]+):([0-9a-fA-F]+):(\d+)\b',line)
        if match:locks.add((int(match[1],16),int(match[2],16),int(match[3])))
    return locks


def companion_prerequisites(_module_context, /, tools):
    rows=[]
    for name in _module_context['ALIAS_DIRS']:
        directory=tools/name
        if directory.is_symlink() or not directory.is_dir():
            rows.append(_module_context['issue']('companion-layout',directory,'bootstrap companion must be a physical code directory',
                              'Restore a physical code directory from reviewed source before bootstrap.'));continue
        for runtime,kind in _module_context['COMPANION_RUNTIME'].items():
            member=tools/runtime
            if member.parent==directory and member.exists() and ((kind=='directory')!=member.is_dir()):
                rows.append(_module_context['issue']('runtime-type',member,'companion runtime placeholder type differs from custody',
                                  'Supervisor reconciles this runtime path to the reviewed file/directory type while preserving held lock inodes.'))
        errors=[]
        members=_module_context['walk_members'](directory,errors)
        for error in errors:rows.append(_module_context['issue']('companion-inventory',directory,str(error),'Restore complete readable inventory; do not omit directories.'))
        for path in members:
            relative=path.relative_to(tools);kind=_module_context['companion_class'](relative)
            if path.is_symlink():
                rows.append(_module_context['issue']('companion-symlink',path,'bootstrap companion symlink cannot be qualified or relocated safely',
                                  'Review its target; replace with qualified regular source or relocate it manually retaining bytes.'));continue
            if not path.is_dir() and not path.is_file():
                rows.append(_module_context['issue']('companion-special',path,'nonregular companion member',
                                  'Quiesce its owner and explicitly migrate runtime custody outside code.'));continue
            if kind=='archive':
                # One prerequisite per maximal relocation; manifest lists every byte.
                if any(_module_context['companion_class'](parent)=='archive' for parent in relative.parents if parent!=_module_context['Path']('.')):continue
                rows.append(_module_context['issue']('archive-relocation',path,'backup/evidence/cache must be retained outside the code alias',
                                  f'Run bash sup/land.sh --prepare-bootstrap --tools-root {_module_context['shlex'].quote(str(tools))} <candidate>; review the manifest, then supervisor runs the same command with --apply.'))
            elif kind=='code' and _module_context['mutable_member'](path.relative_to(directory)):
                rows.append(_module_context['issue']('unclassified-runtime',path,'mutable companion cannot become a readonly alias',
                                  'Review the writer; add a reviewed runtime bind preserving its inode, or classify historical evidence for retained relocation; rerun both gates.'))
    return rows


def verify_companion_aliases(_module_context, /, tools):
    rows=_module_context['companion_prerequisites'](tools)
    if rows:raise _module_context['Prerequisites'](rows)


def archive_inventory(_module_context, /, path):
    result={};errors=[]
    members=[path,*_module_context['walk_members'](path,errors)] if path.is_dir() else [path]
    if errors:raise ValueError('incomplete archive inventory: '+str(errors))
    held=_module_context['held_lock_inodes']()
    device=path.stat().st_dev
    for member in members:
        if member.is_symlink():raise ValueError('archive refuses symlink: '+str(member))
        st=member.stat()
        if st.st_dev!=device or _module_context['os'].path.ismount(member):raise ValueError('archive crosses filesystem or mount: '+str(member))
        if (_module_context['os'].major(st.st_dev),_module_context['os'].minor(st.st_dev),st.st_ino) in held:
            raise ValueError('archive member has a held lock; quiesce its writer, never move held runtime: '+str(member))
        rel='.' if member==path else member.relative_to(path).as_posix()
        if _module_context['stat'].S_ISDIR(st.st_mode):result[rel]=dict(type='directory',mode=_module_context['stat'].S_IMODE(st.st_mode))
        elif _module_context['stat'].S_ISREG(st.st_mode):
            with member.open('rb') as stream:
                sha256=_module_context['hashlib'].file_digest(stream,'sha256').hexdigest()
            result[rel]=dict(type='file',mode=_module_context['stat'].S_IMODE(st.st_mode),bytes=st.st_size,sha256=sha256)
        else:raise ValueError('archive refuses nonregular member: '+str(member))
    return result
