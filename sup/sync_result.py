"""Durable sync outcome for every manual and periodic attempt."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,errno,fcntl,hashlib,json,math,os,re,stat,sys,tempfile,time,uuid
from pathlib import Path
from pr_lifecycle import save

CLOCK_SKEW_SECONDS=120
MAX_AGE_SECONDS=600
# Worker baloot-state owns this file; the central watchdog reads pushed sync-result.json history only.
HISTORY='.sync-history.json'
RESOLVED_HISTORY_LIMIT=50
EMBEDDED_UNRESOLVED_LIMIT=50
EMBEDDED_HISTORY_LIMIT=52
OVERFLOW_IDENTITY_LIMIT=128
MAX_SYNC_JSON_BYTES=64*1024*1024

def _read_json_snapshot(path,limit,noun):
    """Read and parse one bounded snapshot of a regular JSON file."""
    flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC
    try:fd=os.open(path,flags)
    except OSError as exc:
        if exc.errno==errno.ENOENT:raise ValueError(noun+' input missing') from exc
        if exc.errno==errno.ELOOP:raise ValueError('symlink '+noun+' input') from exc
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):raise ValueError(noun+' input is not a regular file')
        chunks=[];remaining=limit+1
        while remaining:
            chunk=os.read(fd,min(65536,remaining))
            if not chunk:break
            chunks.append(chunk);remaining-=len(chunk)
    finally:os.close(fd)
    raw=b''.join(chunks)
    if len(raw)>limit:raise ValueError(f'{noun} input exceeds {limit} bytes')
    try:return json.loads(raw)
    except (UnicodeDecodeError,json.JSONDecodeError,RecursionError) as exc:
        raise ValueError('malformed '+noun) from exc

def _peer_reconciliation(path):
    value=_read_json_snapshot(path,MAX_SYNC_JSON_BYTES,'peer reconciliation')
    if not isinstance(value,dict) or not isinstance(value.get('reconciliation'),dict):
        raise ValueError('malformed peer reconciliation')
    peer=value['reconciliation'];fields=('attempt','deferred','expected_hashes','installed_hashes')
    if any(k not in peer for k in fields):raise ValueError('malformed peer reconciliation')
    if not isinstance(peer['attempt'],str) or not re.fullmatch('[0-9a-f]{32}',peer['attempt']):
        raise ValueError('malformed peer reconciliation')
    deferred=peer['deferred']
    if not isinstance(deferred,list) or any(not isinstance(n,str) for n in deferred) or len(set(deferred))!=len(deferred):
        raise ValueError('malformed peer reconciliation')
    for key in ('expected_hashes','installed_hashes'):
        hashes=peer[key]
        if not isinstance(hashes,dict) or any(not isinstance(n,str) or
                (digest is not None and (not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest)))
                for n,digest in hashes.items()):raise ValueError('malformed peer reconciliation')
    return {k:peer[k] for k in fields}

def _full_coverage_success(row):
    """A full periodic snapshot is the bounded fallback for oversized overflow."""
    return (row.get('status')=='ok' and row.get('pr') is None and row.get('converged') is True and
            row.get('deferred_names')==[] and row.get('unresolved_prs')==[] and
            isinstance(row.get('state_revision'),str) and bool(re.fullmatch('[0-9a-f]{64}',row['state_revision'])) and
            isinstance(row.get('pr_revisions'),dict))

def _success_resolves_failure(success,failure,*,omitted_identity=False):
    """Apply the same recovery rule to a full failure row and its summary identity."""
    if success.get('status') not in ('ok','expected-quarantine'):return False
    kind=failure.get('kind')
    if kind=='overflow':return False
    # Old embedded identities did not record kind. Their scope is ambiguous,
    # so only a complete periodic authority snapshot can close them.
    if omitted_identity and kind is None:return _full_coverage_success(success)
    if kind=='legacy' and failure.get('pr') is None:return _full_coverage_success(success)
    if kind not in ('legacy','periodic','pr'):return _full_coverage_success(success)
    failed_pr=failure.get('pr')
    pr=success.get('pr')
    if failed_pr is None:return pr is None
    failed_revision=failure.get('requested_revision')
    return pr==failed_pr and (failed_revision is None or failed_revision==success.get('requested_revision'))

def _verify_history(value):
    """Validate a self-contained receipt chain and return rows plus open failures."""
    if not isinstance(value,dict):raise ValueError('malformed sync history')
    rows=value.get('rows')
    if value.get('version')!=1 or not isinstance(rows,list):raise ValueError('malformed sync history')
    previous='';unresolved=[]
    for row in rows:
        if not isinstance(row,dict) or row.get('previous')!=previous:raise ValueError('broken sync history chain')
        digest=row.get('chain_sha256');body={k:v for k,v in row.items() if k!='chain_sha256'}
        if digest!=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest():raise ValueError('invalid sync history digest')
        previous=digest
        supersedes=row.get('supersedes',[])
        if not isinstance(supersedes,list):raise ValueError('invalid sync supersession')
        unresolved=[item for item in unresolved if item['attempt'] not in supersedes]
        overflow_resolves=row.get('overflow_resolves',[])
        if not isinstance(overflow_resolves,list):raise ValueError('invalid overflow resolution')
        omitted=row.get('omitted_failures')
        if omitted is not None:
            if not isinstance(omitted,list):raise ValueError('invalid omitted failure identities')
            for identity in omitted:
                if (not isinstance(identity,dict) or
                        not {'attempt','pr','requested_revision'}.issubset(identity) or
                        not isinstance(identity.get('attempt'),str) or
                        (identity.get('pr') is not None and not isinstance(identity.get('pr'),str)) or
                        (identity.get('requested_revision') is not None and
                         not isinstance(identity.get('requested_revision'),str))):
                    raise ValueError('invalid omitted failure identity')
        resolved=set(overflow_resolves)
        for item in unresolved:
            if item.get('kind')=='overflow' and isinstance(item.get('omitted_failures'),list):
                item['omitted_failures']=[identity for identity in item['omitted_failures'] if identity.get('attempt') not in resolved]
        if _full_coverage_success(row):
            unresolved=[item for item in unresolved if item.get('kind')!='overflow' or not item.get('coverage_required')]
        unresolved=[item for item in unresolved if item.get('kind')!='overflow' or item.get('coverage_required') or item.get('omitted_failures')]
        if row.get('status') in ('failed','deferred'):
            failure=row
            if row.get('kind')=='overflow' and not isinstance(row.get('omitted_failures'),list):
                # Older embedded summaries have no identities. Preserve their
                # alert until a complete periodic snapshot supplies coverage.
                failure=dict(row,omitted_failures=[],coverage_required=True)
            unresolved.append(failure)
    return rows,unresolved

def _legacy_receipt_history(current):
    """Seed a conservative legacy failure, or allow empty only for absent/ok receipts."""
    if isinstance(current,dict) and current.get('status') in ('failed','deferred'):
        row=dict(attempt=str(current.get('attempt') or 'legacy-historyless'),kind='legacy',
                 status=current['status'],reason=str(current.get('reason') or ''),
                 pr=str(current['pr']) if current.get('pr') is not None else None,
                 requested_revision=current.get('requested_revision'))
        return _verify_history(_seal([row]))
    return [],[]

def receipt_history(state,current=None):
    """Return verified worker history; a pushed receipt is only a legacy fallback."""
    path=Path(state)/HISTORY
    if path.is_symlink():raise ValueError('symlink sync history')
    if path.exists():value=json.loads(path.read_text())
    else:
        value=current.get('history') if isinstance(current,dict) else None
        if not isinstance(value,dict):
            return _legacy_receipt_history(current)
    rows,unresolved=_verify_history(value)
    return (rows,unresolved) if rows else _legacy_receipt_history(current)

def embedded_history(result):
    """Validate only the history transported in the receipt to the central host."""
    value=result.get('history') if isinstance(result,dict) else None
    if not isinstance(value,dict):return [],[]
    return _verify_history(value)

def _seal(rows):
    previous='';sealed=[]
    for source in rows:
        row={k:v for k,v in source.items() if k not in ('previous','chain_sha256')}
        row['previous']=previous
        row['chain_sha256']=hashlib.sha256(json.dumps(row,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        previous=row['chain_sha256'];sealed.append(row)
    return dict(version=1,rows=sealed)

def _compact_history(rows,unresolved):
    open_attempts={row['attempt'] for row in unresolved}
    resolved=[row for row in rows if row.get('attempt') not in open_attempts]
    current={row.get('attempt'):row for row in unresolved}
    kept={row.get('attempt'):current.get(row.get('attempt'),row) for row in rows if row.get('attempt') in open_attempts}
    kept.update({row.get('attempt'):row for row in resolved[-RESOLVED_HISTORY_LIMIT:]})
    return _seal([kept[row.get('attempt')] for row in rows if row.get('attempt') in kept])

def _embedded_history(history,unresolved):
    """Keep the pushed audit bounded while preserving a CRIT for overflow."""
    rows=history['rows'];latest=rows[-1]
    prior_overflow=[row for row in unresolved if row.get('kind')=='overflow']
    ordinary=[row for row in unresolved if row.get('kind')!='overflow']
    selected=list(ordinary[-EMBEDDED_UNRESOLVED_LIMIT:])
    omitted_rows=ordinary[:-len(selected)] if len(ordinary)>len(selected) else []
    prior_identities=[identity for row in prior_overflow for identity in row.get('omitted_failures',[])]
    all_identities=prior_identities+[dict(attempt=row.get('attempt'),kind=row.get('kind') or
                                          ('periodic' if row.get('pr') is None else 'pr'),
                                          pr=row.get('pr'),requested_revision=row.get('requested_revision'))
                                     for row in omitted_rows]
    if prior_overflow or omitted_rows:
        identities='\n'.join(str(identity.get('attempt','')) for identity in all_identities)
        digest=hashlib.sha256(identities.encode()).hexdigest()[:16]
        coverage_required=(any(row.get('coverage_required') for row in prior_overflow) or
                           len(all_identities)>OVERFLOW_IDENTITY_LIMIT)
        omitted_failures=[] if coverage_required else all_identities
        omitted=len(all_identities) if not coverage_required else sum(1 for row in prior_overflow)+len(omitted_rows)
        selected.insert(0,dict(attempt='unresolved-overflow-'+digest,kind='overflow',status='failed',
                               reason=f'{omitted} unresolved sync failures are represented by this bounded summary; inspect worker history',
                               pr=None,requested_revision=None,supersedes=[],omitted_failures=omitted_failures,
                               coverage_required=coverage_required))
    if latest.get('attempt') not in {row.get('attempt') for row in selected}:selected.append(latest)
    minimal=[]
    for row in selected:
        minimal.append({k:(str(v)[:256] if k=='reason' else v) for k,v in row.items()
                        if k in ('attempt','kind','status','reason','pr','requested_revision','supersedes',
                                 'omitted_failures','coverage_required')})
    return _seal(minimal)

def _quarantine_history(path):
    stamp=f'{time.time_ns()}'
    target=path.with_name(path.name+'.corrupt.'+stamp)
    path.replace(target)
    return target

def _read_current(state):
    path=Path(state)/'sync-result.json'
    try:
        value=json.loads(path.read_text()) if path.exists() else None
        if value is not None and not isinstance(value,dict):raise ValueError('malformed sync result')
        return value
    except (OSError,ValueError,TypeError):
        if path.exists() or path.is_symlink():
            path.replace(path.with_name(path.name+'.corrupt.'+str(time.time_ns())))
        # An unreadable receipt cannot prove that the prior attempt was clean.
        return dict(status='failed',attempt='legacy-unreadable-receipt',
                    reason='current sync receipt is unreadable')

def _append_history(state,row,pr,revision):
    from state_generation import checked_member
    path=checked_member(Path(state),Path(state)/HISTORY,'sync history')
    current=_read_current(state)
    try:rows,unresolved=receipt_history(state,current)
    except (OSError,ValueError,TypeError,KeyError):
        if path.exists() or path.is_symlink():_quarantine_history(path)
        try:rows,unresolved=receipt_history(state,current)
        except (ValueError,TypeError,KeyError):
            try:rows,unresolved=embedded_history(current or {})
            except (ValueError,TypeError,KeyError):rows,unresolved=[],[]
            if not rows:rows,unresolved=_legacy_receipt_history(current)
    # A single rule owns recovery semantics for full rows and omitted identities.
    supersedes=[];overflow_resolves=[]
    if row['status'] in ('ok','expected-quarantine'):
        success_row=dict(row,pr=str(pr) if pr is not None else None,requested_revision=revision)
        for failed in unresolved:
            if failed.get('kind')=='overflow':
                if failed.get('coverage_required'):
                    if _success_resolves_failure(success_row,dict(kind='legacy',pr=None)):
                        supersedes.append(failed['attempt'])
                else:
                    for identity in failed.get('omitted_failures',[]):
                        if _success_resolves_failure(success_row,identity,omitted_identity=True):
                            overflow_resolves.append(identity.get('attempt'))
                continue
            # Historical full rows without a kind use their durable scope;
            # legacy rows retain their explicit full-coverage requirement.
            if failed.get('kind') is None:
                failed=dict(failed,kind='periodic' if failed.get('pr') is None else 'pr')
            if _success_resolves_failure(success_row,failed):supersedes.append(failed['attempt'])
    if overflow_resolves:row['overflow_resolves']=sorted(set(overflow_resolves))
    entry=dict(row,pr=str(pr) if pr is not None else None,requested_revision=revision,
               previous=rows[-1]['chain_sha256'] if rows else '',supersedes=supersedes)
    entry['chain_sha256']=hashlib.sha256(json.dumps(entry,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    all_rows=rows+[entry]
    full_history=_seal(all_rows)
    _,open_rows=_verify_history(full_history)
    history=_compact_history(full_history['rows'],open_rows)
    # Persist history first. If the following result replacement is interrupted,
    # the next publish reads this chain and republishes a matching result.
    save(path,history,durable=True)
    _,open_rows=_verify_history(history)
    row['history']=_embedded_history(history,open_rows)
    row['supersedes']=supersedes
    return row

def outstanding(state):
    from state_generation import state_root,transfer_receipt,conflict_alerts
    state=state_root(state);receipt=transfer_receipt(state)
    names=set(receipt.get('deferred',[]))|set(receipt.get('peer',{}).get('deferred',[]))
    for _,alert,members in conflict_alerts(state):
        if alert.get('status')=='quarantined':names.update(members)
    return sorted(names),receipt

def relevant(names,pr):
    if pr is None:return bool(names)
    # Unknown/global authority is unresolved for every exact consumer.
    return any(not (m:=re.search(r'-([0-9]+)(?:\D|$)',name)) or m[1]==str(pr) for name in names)

def authority_drift(record,receipt,pr=None,expected=None):
    """The receipt attests the bytes now present, not just a prior install."""
    from state_generation import authoritative,terminal_authority
    scoped=terminal_authority(record,pr)|terminal_authority(expected or dict(files={}),pr)
    def source(name):
        match=re.search(r'-([0-9]+)(?:\D|$)',name)
        return name in scoped or (pr is None and name.startswith('task-terminal/')) or authoritative(name,str(pr) if pr is not None else match[1] if match else '')
    current=dict(record['files'],**record.get('authority',{}));drift=set();known=set()
    for section in (receipt,receipt.get('peer',{})):
        for inventory in ('expected_hashes','installed_hashes'):
            for name,digest in section.get(inventory,{}).items():
                if not source(name):continue
                known.add(name)
                if current.get(name,{}).get('sha256')!=digest:drift.add(name)
    # General state is a complete inventory. A newly created source record has
    # not been accepted by either peer yet. Separately transferred, excluded
    # decision controls remain in their own verified inventory contract.
    drift.update(n for n in record['files'] if source(n) and n not in known)
    return drift

def expected_quarantine(row):
    """A verified exchange exception, explicitly NOT authority convergence.

    Only exact evidence inventories pinned by a central owner hold are eligible.
    A missing legacy identity sidecar is pinned as absence, never fabricated.
    New names, changed bytes, missing acknowledgement and exact release refuse.
    """
    from state_generation import evidence_names
    pins=row.get('expected_quarantines',{})
    if not isinstance(pins,dict) or not pins or row.get('transport')!='complete' or row.get('converged') is not False:return False
    installation=row.get('installation')
    if (not isinstance(installation,dict) or not isinstance(installation.get('peer'),dict) or
            not isinstance(row.get('observed_hashes'),dict) or not isinstance(row.get('deferred_names'),list) or
            any(not isinstance(n,str) for n in row['deferred_names'])):return False
    for section in (installation,installation['peer']):
        if any(not isinstance(section.get(k),dict) for k in ('expected_hashes','installed_hashes')):return False
    names=set()
    for pr,pin in pins.items():
        if not isinstance(pr,str) or not re.fullmatch('[1-9][0-9]*',pr) or not isinstance(pin,dict):return False
        pair=set(evidence_names(pr))
        if pin.get('version')!=1 or pin.get('pr')!=pr or pin.get('basis')!='central-owner-hold':return False
        if not re.fullmatch('[0-9a-f]{64}',str(pin.get('hold_sha256',''))):return False
        for key in ('worker_hashes','central_hashes'):
            hashes=pin.get(key)
            if not isinstance(hashes,dict) or set(hashes)!=pair:return False
            if any(not re.fullmatch('[0-9a-f]{64}',str(h)) and not (n.endswith('.identity.json') and h is None) for n,h in hashes.items()):return False
        for name in pair:
            # Pinned absence must be an explicit observation/acknowledgement,
            # never a missing receipt field interpreted through dict.get().
            if name not in row['observed_hashes']:return False
            if any(name not in section['expected_hashes'] for section in (installation,installation['peer'])):return False
            if name not in installation['peer']['installed_hashes']:return False
            if row.get('observed_hashes',{}).get(name)!=pin['worker_hashes'][name]:return False
            for section in (row.get('installation',{}),row.get('installation',{}).get('peer',{})):
                if section.get('expected_hashes',{}).get(name)!=pin['central_hashes'][name]:return False
            if row.get('installation',{}).get('peer',{}).get('installed_hashes',{}).get(name)!=pin['central_hashes'][name]:return False
        names.update(pair)
    return names==set(row.get('deferred_names',[]))

def validate_central_exception(state,row):
    """Recheck central hold, pin and canonical bytes before accepting delivery."""
    from state_generation import snapshot,conflict_alerts
    if not expected_quarantine(row):raise ValueError('invalid expected quarantine receipt')
    record=snapshot(state,'khalidWorks')
    alerts={str(a.get('pr')):a for _,a,_ in conflict_alerts(Path(state))}
    for pr,pin in row['expected_quarantines'].items():
        custody=record['custody'].get(pr,{})
        alert=alerts.get(pr,{})
        if (custody.get('hold_blocked') or custody.get('owner_hold')!=pin['hold_sha256'] or
                alert.get('expected_quarantine')!=pin or not alert.get('expected_active') or
                alert.get('status')!='quarantined' or
                any(record['files'].get(n,{}).get('sha256')!=h for n,h in pin['central_hashes'].items())):
            raise ValueError('central expected quarantine changed: '+pr)
    # An additional central conflict cannot hide behind the worker's exception.
    unresolved,receipt=outstanding(state)
    if (set(unresolved)|authority_drift(record,receipt))!=set(row['deferred_names']):raise ValueError('unexpected central divergence')

def success(row,generation,revision=None,pr=None,now=None):
    now=time.time() if now is None else now
    # Generic landing verifies the completed exchange with an explicit exception;
    # exact PR consumers still require status=ok and their matching revision.
    held=isinstance(row,dict) and row.get('status')=='expected-quarantine' and pr is None and revision is None and expected_quarantine(row)
    return (isinstance(row,dict) and row.get('version')==1 and (row.get('status')=='ok' or held) and
        type(row.get('observed')) in (int,float) and math.isfinite(row['observed']) and -CLOCK_SKEW_SECONDS<=now-row['observed']<=MAX_AGE_SECONDS+CLOCK_SKEW_SECONDS and
        row.get('code_generation')==generation and bool(re.fullmatch('[0-9a-f]{64}',generation or '')) and
        isinstance(row.get('state_revision'),str) and bool(re.fullmatch('[0-9a-f]{64}',row['state_revision'])) and
        (held or not relevant(row.get('deferred_names',[]),pr)) and
        (pr is None or row.get('pr_revisions',{}).get(str(pr))==revision))

def transported(row,generation):
    """A completed exchange can carry unresolved authority; never certify it."""
    return (isinstance(row,dict) and row.get('status') in ('ok','deferred','expected-quarantine') and
            success(dict(row,status='ok',deferred_names=[]),generation))

def record_peer(state,path):
    from state_generation import state_root,transfer_receipt,checked_member
    state=state_root(state)
    peer=_peer_reconciliation(path)
    with checked_member(state,state/'.claimlock.mutex','state mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        row=transfer_receipt(state);row['peer']=peer
        received=dict(row.get('received_hashes',{}))
        # A successful push is also a central acknowledgement. Remember it
        # before the next pull, including the first worker-only publication.
        received.update({n:digest for n,digest in peer['expected_hashes'].items()
                         if n not in peer['deferred'] and peer['installed_hashes'].get(n)==digest})
        row['received_hashes']=received
        save(checked_member(state,state/'state-generation.json','state receipt'),row)

def authority_files(record,pr):
    from state_generation import authoritative,terminal_authority
    scoped=terminal_authority(record,pr)
    files={n:r for n,r in dict(record['files'],**record.get('authority',{})).items()
           if authoritative(n,pr) or n in scoped}
    database=files.get('evidence/index.sqlite3')
    if database and 'data' in database:
        from primary_evidence_parts.evidence import project_index
        raw=base64.b64decode(database['data'],validate=True)
        projected,digest=project_index(raw,pr,tempfile.gettempdir())
        files['evidence/index.sqlite3']=dict(
            database,data=base64.b64encode(projected).decode(),sha256=digest,
        )
    return files

def authority_code(captured_payload=None):
    import state_generation
    module_file=Path(state_generation.__file__)
    pilot_root=module_file.parents[1]
    digest=hashlib.sha256()
    package=module_file.parent/'state_generation_parts'
    sources=(module_file,*sorted(package.glob('*.py')))
    for source in sources:
        relative=source.relative_to(module_file.parent).as_posix()
        digest.update(relative.encode('utf-8'))
        digest.update(b'\0')
        if captured_payload is None:
            raw=source.read_bytes()
        else:
            name=(Path('baloot-autopilot3')/source.relative_to(pilot_root)).as_posix()
            try:
                raw=captured_payload.contents[name]
            except KeyError as error:
                raise ValueError('captured payload missing authority code file') from error
        digest.update(raw)
    return digest.hexdigest()

def check_exact_code(state,manifest,generation):
    pointer=Path(state).parent.parent/'codex-tasks/.ap3-current.json'
    installed=json.loads(pointer.read_text())['generation']
    if installed!=generation or manifest['code_generation']!=generation:
        raise ValueError('code generation mismatch: requested='+generation+' worker='+installed+' central='+manifest['code_generation'])
    if authority_code()!=manifest['authority_code']:
        raise ValueError('state_generation.py authority code mismatch: worker rules differ from central')

def export_exact(state,pr,requested_revision,generation,*,captured_payload=None):
    # LIBRARY_ADMISSION: captured identity and wire entries | repo:sup/code_generation.py#SourcePayload |
    # identity, wire_entries | main cde1e50d, sup/code_generation.py:251-264, checked 2026-11-28 |
    # sup/release_bundle/pack_release.py, sup/sync_result.py
    # LIBRARY_ADMISSION: PR revision lock and authority export | repo:sup/sync_result.py#export_exact |
    # export_exact(..., captured_payload=...) | main cde1e50d, sup/sync_result.py:417-435,
    # checked 2026-11-28 | sup/sync_result.py
    if captured_payload is None:
        from code_generation import source_generation
        current=source_generation(Path(state).parent.parent)['generation']
    else:
        current=captured_payload.identity()
    from state_generation import snapshot,pr_revision,revision
    if current!=generation:raise ValueError('central code generation mismatch: requested='+generation+' central='+current)
    with (Path(state)/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        record = snapshot(state, claim_locked=True)
        actual = pr_revision(record, pr)
        if actual!=requested_revision:raise ValueError('central PR revision mismatch: requested='+requested_revision+' central='+actual)
        files=authority_files(record,pr)
        for name,row in files.items():
            if 'data' not in row:
                if name == 'evidence/index.sqlite3':
                    captured=record['files'][name]
                    if captured['sha256'] != row['sha256']:
                        raise ValueError('central authority changed: ' + name)
                    row['data']=captured['data']
                    continue
                path=Path(state)/name
                if path.is_symlink():raise ValueError('symlink authority: '+name)
                raw=path.read_bytes()
                digest = hashlib.sha256(raw).hexdigest()
                if digest != row['sha256']:
                    raise ValueError('central authority changed: ' + name)
                row['data']=base64.b64encode(raw).decode()
        return dict(version=1,files=files,revision=revision(files),pr=str(pr),requested_revision=requested_revision,
                    code_generation=generation,authority_code=authority_code(captured_payload))

def install_exact(state,manifest,pr,requested_revision,generation):
    from state_generation import snapshot,pr_revision,install
    check_exact_code(state,manifest,generation)
    if manifest['pr']!=str(pr) or manifest['requested_revision']!=requested_revision or pr_revision(manifest,pr)!=requested_revision:
        raise ValueError('invalid exact authority manifest for requested PR revision')
    # This compiled operation is the worker's central-authority receiver. An
    # inherited/default host label must neither classify it as a worker upload
    # nor derive central counter authority from the worker's retained ledger.
    # The central dispatcher never exposes this local installation operation.
    baseline=snapshot(state,'sknana')
    incoming=dict(manifest,deleted=sorted(set(authority_files(baseline,pr))-set(manifest['files'])))
    return install(state,incoming,baseline,exact_pr=pr,worker_output=False)

def publish(state,*args,**kwargs):
    from state_generation import state_root,checked_member
    state=state_root(state)
    with checked_member(state,state/'.claimlock.mutex','state mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return _publish_locked(state,*args,**kwargs)

def _publish_locked(state,status,generation,reason='',pr=None,requested_revision=None,requested_generation=None,manifest_path=None):
    from state_generation import snapshot,pr_revision
    if status!='ok':reason=reason.strip() or 'sync failed without a phase diagnostic'
    try:
        record = snapshot(state, claim_locked=True)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        if status=='ok':raise
        # A failed state read must not prevent recording the original failure.
        reason+='; failure snapshot unavailable: '+str(exc)
        record=dict(files={},revision='')
    if status=='ok' and requested_revision is not None:
        try:
            manifest=json.loads(Path(manifest_path).read_text())
            check_exact_code(state,manifest,requested_generation)
            if generation!=requested_generation:raise ValueError('receipt code generation mismatch')
            actual=pr_revision(record,pr)
            expected=authority_files(manifest,pr);observed=authority_files(record,pr)
            different=sorted(n for n in expected.keys()|observed.keys() if expected.get(n,{}).get('sha256')!=observed.get(n,{}).get('sha256'))
            if manifest['requested_revision']!=requested_revision or actual!=requested_revision or different:
                raise ValueError('worker PR revision mismatch: requested='+requested_revision+' worker='+actual+'; differing files: '+', '.join(different))
        except (OSError,ValueError,TypeError,KeyError) as exc:
            status='failed';reason=str(exc)
    deferred,installation=outstanding(state)
    if status=='ok':deferred=sorted(set(deferred)|authority_drift(record,installation,pr if requested_revision is not None else None,manifest if requested_revision is not None else None))
    installation={k:v for k,v in installation.items() if k in ('attempt','deferred','pending_deletions','expected_hashes','installed_hashes','peer')}
    if status=='ok' and relevant(deferred,pr if requested_revision is not None else None):
        status='deferred';reason='transport complete; authority unresolved: '+', '.join(deferred)
    prs={m[1] for n in record['files'] if (m:=re.search(r'(?:evidence|guidance|fixcount|owner-continue)-([0-9]+)',n))}
    if pr is not None:
        if not re.fullmatch('[1-9][0-9]*',str(pr)):raise ValueError('invalid requested PR snapshot')
        prs.add(str(pr))
    unresolved_prs=sorted({m[1] for n in deferred if (m:=re.search(r'-([0-9]+)(?:\D|$)',n))})
    observed=dict(record['files'],**record.get('authority',{}))
    row=dict(version=1,attempt=uuid.uuid4().hex,status=status,transport='failed' if status=='failed' else 'complete',
             converged=status=='ok' and not deferred,deferred_names=deferred,unresolved_prs=unresolved_prs,installation=installation,
             observed_hashes={n:observed.get(n,{}).get('sha256') for n in deferred},
             observed=time.time(),code_generation=generation,state_revision=record['revision'],pr_revisions={pr:pr_revision(record,pr) for pr in prs},reason=reason)
    if status=='deferred' and requested_revision is None:
        from state_generation import conflict_alerts
        row['expected_quarantines']={str(a['pr']):a['expected_quarantine'] for _,a,_ in conflict_alerts(Path(state))
                                    if a.get('status')=='quarantined' and a.get('expected_active') and a.get('expected_quarantine')}
        if expected_quarantine(row):
            row.update(status='expected-quarantine',reason='transport verified with pinned central owner hold; authority remains quarantined: '+', '.join(deferred))
    from state_generation import checked_member
    _append_history(state,row,pr,requested_revision)
    save(checked_member(Path(state),Path(state)/'sync-result.json','sync result'),row);return row
if __name__=='__main__':
    if sys.argv[1]=='publish':
        row=publish(*sys.argv[2:]);print(json.dumps(row))
        if row['status']=='failed' and sys.argv[3]=='ok':print(row['reason'],file=sys.stderr);sys.exit(1)
    elif sys.argv[1]=='record-peer':record_peer(*sys.argv[2:])
    elif sys.argv[1]=='export-exact':print(json.dumps(export_exact(*sys.argv[2:])))
    elif sys.argv[1]=='install-exact':
        state,path,pr,requested_revision,generation=sys.argv[2:]
        install_exact(state,json.loads(Path(path).read_text()),pr,requested_revision,generation)
    elif sys.argv[1]=='verify':
        state=Path(sys.argv[2]);row=json.loads((state/'sync-result.json').read_text());generation=(state.parent.parent/'codex-tasks/.ap3-current.json')
        current=json.loads(generation.read_text())['generation'];print('SYNC-EXACT OK' if success(row,current,sys.argv[4],sys.argv[3]) else 'SYNC-EXACT REFUSED');sys.exit(0 if success(row,current,sys.argv[4],sys.argv[3]) else 1)
