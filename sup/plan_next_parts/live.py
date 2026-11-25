"""Plan chooser live; explicit call-time context preserves public dependency seams."""


def admission_inputs(_module_context, /, a):
    state = _module_context['Path'](a.state)
    paths = {_module_context['Path'](getattr(a, name)) for name in ('plan', 'completions', 'receipt') if getattr(a, name, None)}
    from agreement_producer_parts.source_routes import route
    from agreement_producer_parts.input_context import options
    from plan_next_parts.source_context import tasks_root
    tasks=tasks_root(a,_module_context['TASKS'])
    paths.update(_module_context['Path'](p) for k,p in route(tasks, options(a)).items() if k not in ('version','tasks','artifact_context_reader'))
    paths.update({
             tasks/'roadmap-current.json', tasks/'ADOPTION-IN-PROGRESS',
             state/'plan-admissions.jsonl', state/'heavy-gate-pass.tsv',
             state/'no-light-gate-codes', state/'sup-reviewed', state/'owner-request.json',
             state/'audit-binding-invalid', state/'slot-merged-heads', state/'merge-observed-main',
             state/'plan-observed-main', state/'current', state/'merged'})
    paths.update(_module_context['claim_files'](state)); paths.update(_module_context['queue_files'](state));paths.update((state/'task-terminal').glob('*.json'))
    queue_roots = (state/'priority-queue', state/'dedicated-queue')
    paths.update(queue_roots)
    paths.update((state/'plan-packets').glob('*.md'))
    paths.update((state/'plan-scopes').glob('*.json'))
    paths.update(state.glob('owner-*'))
    # Agreement bytes are pinned per selected slice by agreement()/local_check.
    import os, stat
    identities = {}
    for path in sorted(paths):
        try:
            info = path.lstat()
            queue_root = next((root for root in queue_roots if path == root or root in path.parents), None)
            rejected_queue_entry = bool(queue_root and (
                queue_root.is_symlink() or
                (path != queue_root and (stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode)))))
            if rejected_queue_entry and stat.S_ISLNK(info.st_mode):
                identity = ('symlink', info.st_mode, info.st_ino, info.st_dev,
                            info.st_mtime_ns, info.st_ctime_ns, os.readlink(path))
                identities[str(path)] = _module_context['hashlib'].sha256(
                    _module_context['json'].dumps(identity).encode()).hexdigest()
            elif rejected_queue_entry:
                identities[str(path)] = _module_context['hashlib'].sha256(
                    _module_context['json'].dumps(('queue-entry', info.st_mode, info.st_ino,
                        info.st_dev, info.st_mtime_ns, info.st_ctime_ns)).encode()).hexdigest()
            elif stat.S_ISLNK(info.st_mode):
                # Non-queue symlinks are consumed by their normal readers, which
                # follow regular-file targets. Preserve the old None identity
                # for directories and special targets without opening them.
                identities[str(path)] = _module_context['sha256_file'](path) if path.is_file() else None
            else:
                identities[str(path)] = _module_context['sha256_file'](path) if stat.S_ISREG(info.st_mode) else None
        except FileNotFoundError:
            identities[str(path)] = None
    return identities


def pr_snapshot(_module_context, /, prs):
    return sorted((row['number'], row['title'], row['headRefName'], row['headRefOid'],
                   sorted(row['files']), row['truncated']) for row in _module_context['norm_open'](prs))


def real_env(_module_context, /, a):
    state, repo = _module_context['Path'](a.state), _module_context['Path'](a.repo)
    initial_inputs = getattr(a, 'input_snapshot', None) or _module_context['admission_inputs'](a)
    digest = a.plan_obj.get('_source_sha256')
    if digest and initial_inputs.get(str(_module_context['Path'](a.plan))) != digest:
        raise _module_context['Fatal']('plan changed after parsing; retry selection')

    def git(*args):
        return _module_context['subprocess'].run([_module_context['sys'].executable, str(_module_context['Path'](_module_context['__file__']).with_name('pilot_git.py')), '-C', str(repo), *args], capture_output=True, text=True, timeout=120)

    local = git('rev-parse', 'origin/main').stdout.strip()
    remote = git('ls-remote', 'origin', 'refs/heads/main').stdout.split()
    if not _module_context['HEX40'].fullmatch(local) or not remote or remote[0] != local:
        raise _module_context['Fatal'](f'origin/main in {repo} is not the live main (fetch first): local {local[:8]} remote {(remote or ["?"])[0][:8]}')
    prs = _module_context['snapshot'](a.prs_json) if a.prs_json else _module_context['json'].loads(_module_context['gh'](state, [
        'pr', 'list', '-R', _module_context['REPO'], '--state', 'open', '--limit', '200', '--json', 'number,title,headRefName,headRefOid,files']))
    plan_date = a.merged_since
    merged_rows = _module_context['snapshot'](a.merged_json) if a.merged_json else _module_context['fetch_all_merged'](state)
    if not isinstance(merged_rows, list) or any(not isinstance(r, dict) for r in merged_rows):
        raise _module_context['Fatal']('merged snapshot must be the complete merged-PR records')
    merged = [(r['number'], r['title']) for r in merged_rows]
    mcache = _module_context['Path'].home() / '.cache' / 'baloot-plan-next'

    plan_numbers = sorted({int(m) for s in a.plan_obj['slices'] for k in ('depends_on', 'depends_on_resolved')
                           for d in (s.get(k) or []) if isinstance(d, str)
                           for m in _module_context['re'].findall(r'^merged:#([0-9]+)$', d)})
    known = {}

    def merged_number(n):
        """merged:#N: ONE GraphQL query (aliases) for every merged:#N of the plan, terminal results cached on disk."""
        if (mcache / f'merged-{n}').exists():
            return True
        if not known:
            want = [x for x in plan_numbers if not (mcache / f'merged-{x}').exists()] or [n]
            if n not in want:
                want.append(n)
            q = 'query{repository(owner:"Khalid9814",name:"baloot-platform"){' + ' '.join(
                f'p{x}:pullRequest(number:{x}){{merged}}' for x in want) + '}}'
            data = _module_context['json'].loads(_module_context['gh'](state, ['api', 'graphql', '-f', f'query={q}']))['data']['repository']
            mcache.mkdir(parents=True, exist_ok=True)
            for x in want:
                v = (data.get(f'p{x}') or {}).get('merged') is True
                known[x] = v
                if v:
                    (mcache / f'merged-{x}').write_text('merged\n')
        if n not in known:
            raise _module_context['Fatal'](f'merged state of PR #{n} unknown')
        return known[n]

    age_cache = {}
    commit_index = _module_context['merged_commit_index'](merged_rows)
    def merges_since(base):
        if base not in age_cache:
            age_cache[base] = _module_context['git_merges_since'](repo, base, index=commit_index)
        return age_cache[base]

    def packet_hash(p):
        r = _module_context['subprocess'].run(['bash', str(_module_context['DEF']['packet_hash']), str(p)], capture_output=True, text=True, timeout=30)
        return r.stdout.strip() if r.returncode == 0 else ''

    def overlap(sid, paths):
        try:
            r = _module_context['subprocess'].run(['/usr/bin/python3', str(_module_context['DEF']['overlap']), '--self-task', sid, *paths],
                               cwd=str(repo), capture_output=True, text=True, timeout=300)
        except (OSError, _module_context['subprocess'].TimeoutExpired) as exc:
            return 2, str(exc)
        return r.returncode, r.stdout + r.stderr

    env = _module_context['Env'](state, _module_context['norm_open'](prs), merged, merged_number, merges_since, packet_hash, overlap)
    env.agreement_snapshots = {}
    env.input_identity = _module_context['hashlib'].sha256(_module_context['json'].dumps(dict(main=local, open=_module_context['pr_snapshot'](prs), files=initial_inputs), sort_keys=True).encode()).hexdigest()
    from plan_next_parts.source_context import provider as source_provider
    provider=source_provider(a,a.plan_obj,state,repo,merged_rows,prs,_module_context['TASKS'])
    from packet_agreement import check as check_agreement
    def comment(n):
        return provider.api('issues/comments/'+str(n))
    def owner_source(source):
        if not isinstance(source,str) or not source.startswith('ledger:'):
            raise _module_context['Fatal']('owner instruction must cite chained owner chat')
        return provider.owner.block(source)
    def agreement(s, path, base):
        def primary_source(source, sha256=None):
            from agreement_sources import primary_special
            if source.startswith('tasks:'): return provider.task_document(source,sha256)
            if source == 'pilot:plan-administration': return primary_special(source,sha256)
            if source.startswith('repo:'):
                path = source[5:]
                if not _module_context['EXACT_PATH'].fullmatch(path) or '..' in path.split('/'):
                    raise _module_context['Fatal']('primary evidence path is not exact')
                result = git('show', base+':'+path)
                if result.returncode:
                    raise _module_context['Fatal']('primary evidence missing at base: '+path)
                return result.stdout
            # Comments remain useful primary context; they never authorize owner intent.
            match = _module_context['re'].fullmatch(r'https://github.com/Khalid9814/baloot-platform/issues/(1527|929)#issuecomment-([0-9]+)', source)
            if match:
                row = comment(int(match[2]))
                if row.get('issue_url') != f'https://api.github.com/repos/{_module_context['REPO']}/issues/{match[1]}':
                    raise _module_context['Fatal']('primary comment belongs to another issue')
                return row['body']
            return owner_source(source)
        from agreement_producer_parts.task_context import VerifiedPrimary
        primary_source=VerifiedPrimary(primary_source,provider,s['slice_id'],base)
        candidate_source = None
        if s.get('packet_state') == 'EXISTING':
            ref = _module_context['re'].fullmatch(r'#1527 c([0-9]+)', s.get('packet_ref') or '')
            if not ref:
                raise _module_context['Fatal']('EXISTING packet needs an exact #1527 comment reference')
            def candidate_source():
                row = comment(int(ref[1]))
                if row.get('issue_url') != f'https://api.github.com/repos/{_module_context['REPO']}/issues/1527':
                    raise _module_context['Fatal']('candidate source is not on #1527')
                return row['body']
        return check_agreement(_module_context['Path'](a.agreements)/s['slice_id'], s['slice_id'], path, base,
                               comment, owner_source, require_candidate=s.get('packet_state') != 'TO_WRITE' or bool(s.get('packet_source')),
                               primary_source=primary_source, slice_intent=s, candidate_source=candidate_source,
                               owner=provider.owner)
    env.agreement = agreement
    from plan_locks import Locks
    def pr_state(n):
        return __import__('plan_live_status').pr_state(_module_context['json'].loads(_module_context['gh'](state, ['api', f'repos/{_module_context['REPO']}/pulls/{n}']))) if n else None
    def live(sid):
        from plan_locks import slot_live
        return slot_live(state,sid,_module_context['read_texts'](_module_context['claim_files'](state)))
    env.claim_live=live
    env.locks = Locks(_module_context['TASKS']/'locks', env.now, env.open_prs, pr_state, live)
    env.locks.waiters={p:[s['slice_id'] for s in a.plan_obj['slices'] if p in (s.get('lock_files') or [])] for s in a.plan_obj['slices'] for p in (s.get('lock_files') or [])}
    def line_counts(p):
        r = git('show', 'origin/main:'+p)
        return len(r.stdout.splitlines()) if r.returncode == 0 else None
    env.line_counts = line_counts
    history = state/'plan-admissions.jsonl'
    if history.exists():
        env.started = {_module_context['json'].loads(line)['slice_id'] for line in history.read_text().splitlines()}
    if a.plan_obj.get('execution_policy',{}).get('completion_records'):
        from plan_evidence import Provider
        from plan_completion import Completion,identity_ids
        from plan_records import read_records
        provider.agreements=_module_context['Path'](a.agreements);env.agreement=provider.check_agreement;env.locks.decision=provider.lock_decision
        text=provider.file(_module_context['Path'](a.completions),missing=b'').decode()
        provider.inputs['plan']=provider.file(_module_context['Path'](a.plan))
        provider.inputs['completions']=text.encode()
        provider.inputs['merged']=_module_context['json'].dumps(merged_rows).encode();provider.inputs['open']=_module_context['json'].dumps(prs).encode()
        initial=read_records(text,identity_ids(a.plan_obj,provider))
        from plan_overlays import apply as apply_overlays
        env.effective_plan=apply_overlays(a.plan_obj,initial,provider);a.plan_obj=env.effective_plan;provider.plan=a.plan_obj
        env.completion=Completion(a.plan_obj,read_records(text,identity_ids(a.plan_obj,provider)),provider)
        env.point_answer=env.completion.point_answer;env.ready_for_owner=env.completion.ready_for_owner;env.freeze_exception=env.completion.freeze_exception
        last=env.completion.deciding('LR130-REAUDIT-3');env.round3_failed=bool(last and last['outcome']=='FAIL')
        env.started|={s['slice_id'] for s in a.plan_obj['slices'] if any('('+s['slice_id']+')' in p['title'] for p in prs)}
    if (getattr(a, 'cmd', None) == 'choose' and getattr(a, 'slice_id', None) and
            not getattr(a, 'prs_json', None) and not getattr(a, 'merged_json', None)):
        lease_root = state / 'task-leases'
        blocked = set()
        try:
            from task_close import close as task_close
            from task_close import records as task_records
            if lease_root.exists() and (lease_root.is_symlink() or not lease_root.is_dir()):
                raise ValueError('unsafe Task lease inventory')
            leases = sorted(lease_root.glob('*.json')) if lease_root.exists() else []
            for lease_path in leases:
                row = task_records.load(lease_path)
                if (not isinstance(row, dict) or not isinstance(row.get('task_code'), str) or
                        lease_path.name != row['task_code'] + '.json'):
                    raise ValueError('malformed Task lease inventory')
                number = row.get('pr')
                if type(number) is not int or number <= 0:
                    continue
                code = row['task_code']
                try:
                    barrier = task_records.load(task_records.member(
                        state, '.task-close/by-task/' + task_records.sid(code) + '-' +
                        str(row.get('generation')) + '.json'))
                    if row.get('terminal') and isinstance(barrier, dict):
                        event_id = barrier.get('event_id')
                        journal = task_records.load(task_records.journal_path(state, event_id))
                        if not isinstance(journal, dict):
                            raise ValueError('Task close journal is missing or malformed')
                        steps = journal.get('steps')
                        if (journal.get('event_id') == event_id and isinstance(steps, list) and
                                set(('task', 'projection', 'locks', 'completion', 'wake')) <= set(steps)):
                            continue
                except (ValueError, KeyError, TypeError, OSError):
                    blocked.add(code)
                    continue
                if number in {item['number'] for item in _module_context['norm_open'](prs)}:
                    continue
                try:
                    provider_row = _module_context['json'].loads(_module_context['gh'](
                        state, ['api', f"repos/{_module_context['REPO']}/pulls/{number}"]))
                    if not isinstance(provider_row, dict):
                        raise ValueError('Task PR observation malformed')
                except (_module_context['Fatal'], ValueError, KeyError, TypeError, OSError,
                        _module_context['subprocess'].SubprocessError):
                    blocked.add(code)
                    continue
                if provider_row.get('state') == 'open' or provider_row.get('merged') is True:
                    continue
                if provider_row.get('state') != 'closed':
                    blocked.add(code)
                    continue
                try:
                    task_close.reconcile(state, repo, number, wake=lambda _event: None)
                except (ValueError, OSError, KeyError, TypeError,
                        _module_context['subprocess'].SubprocessError):
                    blocked.add(code)
        except _module_context['Fatal']:
            raise
        except (ValueError, KeyError, TypeError, OSError, _module_context['subprocess'].SubprocessError,
                ImportError) as error:
            raise _module_context['Fatal'](
                'terminal Task reconciliation unavailable; selection refused') from error
        dependencies = {}
        for slice_ in a.plan_obj['slices']:
            dependencies[slice_['slice_id']] = set(
                dep for key in ('depends_on', 'depends_on_resolved', 'serialized_after')
                for value in (slice_.get(key) or [])
                for dep in ([value.split()[0]] if key == 'serialized_after' and
                            isinstance(value, str) and value.split() else [value])
                if isinstance(dep, str))
        affected = set(blocked)
        changed = True
        while changed:
            changed = False
            for sid, deps in dependencies.items():
                if sid not in affected and deps & affected:
                    affected.add(sid)
                    changed = True
        env.terminal_problem = lambda sid: (
            'terminal Task close uncertain; custody retained' if sid in affected else None)
    # Select the full verifier first, including the strict Provider backend.
    backend=env.agreement
    def checked_agreement(slice_,path,base):
        from plan_next_parts.admission_snapshot import pin, unchanged
        directory=_module_context['Path'](a.agreements)/slice_['slice_id']
        pin(env.agreement_snapshots,slice_['slice_id'],directory)
        result=backend(slice_,path,base)
        unchanged(env.agreement_snapshots,slice_['slice_id'],directory)
        return result
    env.agreement=checked_agreement
    def local_check():
        if getattr(env,'selected_slice',None) and env.agreement_context.get(env.selected_slice):
            from plan_next_parts.admission_snapshot import unchanged
            try:unchanged(env.agreement_snapshots,env.selected_slice,_module_context['Path'](a.agreements)/env.selected_slice)
            except (OSError,ValueError) as error:raise _module_context['Fatal'](str(error))
        if git('rev-parse', 'origin/main').stdout.strip() != local or _module_context['admission_inputs'](a) != initial_inputs:
            raise _module_context['Fatal']('admission inputs changed during collection; retry selection')
    def revalidate():
        remote_now = git('ls-remote', 'origin', 'refs/heads/main').stdout.split()
        fresh_prs = _module_context['json'].loads(_module_context['gh'](state, ['pr', 'list', '-R', _module_context['REPO'], '--state', 'open', '--limit', '200',
                                        '--json', 'number,title,headRefName,headRefOid,files']))
        if not remote_now or remote_now[0] != local or _module_context['pr_snapshot'](fresh_prs) != _module_context['pr_snapshot'](prs):
            raise _module_context['Fatal']('main/open PR snapshot moved during admission; retry selection')
        local_check()
    @_module_context['contextmanager']
    def publication():
        # The merge slot uses this existing mutex. Never wait for it or hold it
        # while querying remote evidence; a busy lane only defers this candidate.
        with (state.parent/'.baloot.lock').open('a') as lock:
            try:
                _module_context['fcntl'].flock(lock, _module_context['fcntl'].LOCK_EX | _module_context['fcntl'].LOCK_NB)
            except BlockingIOError:
                raise _module_context['Fatal']('merge slot busy at admission publication; retry selection')
            local_check()
            yield
    env.revalidate, env.publication = revalidate, publication
    return env
