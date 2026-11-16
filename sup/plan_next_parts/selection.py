"""Plan chooser selection; explicit call-time context preserves public dependency seams."""


def evaluate(_module_context, /, plan, records, env, max_reasons, agreement_report):
    slices = sorted(plan['slices'], key=lambda s: s['order'])
    by_id = {s['slice_id']: s for s in slices}
    titles = env.merged_titles
    strict=bool(plan.get('execution_policy',{}).get('completion_records'))
    completion=getattr(env,'completion',None)
    if strict and completion is None:raise _module_context['Fatal']('v53 completion verifier unavailable')
    if strict:records=[]  # strict records are consumed only by the type-dispatched engine
    done_check = {r['sid'] for r in records if r['kind'] == 'COMPLETION' and r['url'] and r['outcome']}
    done_owner = {r['sid'] for r in records if r['kind'] == 'COMPLETION' and r['owner']}
    gate_met = {r['sid'] for r in records if r['kind'] == 'OWNER-GATE-MET' and r['owner']}
    replan_ok = {r['sid'] for r in records if r['kind'] == 'MINI-REPLAN-APPROVED' and r['owner']}
    ignored = [f"plan-completions.tsv line {r['line']} ({r['sid']}, {r['kind']}) ignored: "
               + ('evidence does not cite the owner' if r['kind'] != 'COMPLETION' or by_id[r['sid']]['kind'] == 'OWNER'
                  else 'CHECK completion needs an https evidence URL and an outcome')
               for r in records
               if (r['kind'] != 'COMPLETION' and not r['owner'])
               or (r['kind'] == 'COMPLETION' and by_id[r['sid']]['kind'] == 'OWNER' and not r['owner'])
               or (r['kind'] == 'COMPLETION' and by_id[r['sid']]['kind'] == 'CHECK' and not (r['url'] and r['outcome']))]

    claims, lock_recovery = [], []
    for p, text, mtime in _module_context['read_texts'](_module_context['claim_files'](env.state)):
        if (p.parent.name == 'claims' and env.now - mtime > _module_context['STALE_CLAIM_S'] and
                not any(_module_context['token_re'](sid).search(text) and (env.claim_live(sid) or any(_module_context['token_re'](sid).search(pr['title'] + ' ' + pr.get('headRefName','')) for pr in env.open_prs))
                        for sid in by_id) and not (env.state / 'current').is_file()):
            lock_recovery.append(f'stale claim {p.name} ({int((env.now - mtime) / 3600)} h old, no live slot): its locks are released')
            continue
        claims.append((p, text))
    claimed = {sid for sid in by_id if any(_module_context['token_re'](sid).search(t) for _, t in claims)}
    queue, quarantined_queue = _module_context['queue_inventory'](env.state)
    ambiguous = []

    def is_done(s):
        if strict:return completion.done(s['slice_id'])
        sid = s['slice_id']
        if s['kind'] == 'PR':
            hits = _module_context['titled'](titles, sid)
            if len(hits) > 1:
                ambiguous.append(f'{sid}: {len(hits)} merged PRs carry ({sid}): ' + ', '.join(f'#{n}' for n in hits))
            return len(hits) == 1
        return sid in (done_check if s['kind'] == 'CHECK' else done_owner)

    def open_pr_for(sid):
        t, low = _module_context['token_re'](sid), _module_context['token_re'](sid.lower())
        return [pr['number'] for pr in env.open_prs
                if f'({sid})' in pr['title'] or t.search(pr['title']) or low.search(pr.get('headRefName', '').lower())]

    def dep_problem(dep):
        if strict:return None if completion.dependency(dep) else dep+': not complete per v53 evidence'
        if not isinstance(dep, str):
            return f'malformed dependency {dep!r}'
        m = _module_context['re'].fullmatch(r'merged:#([0-9]+)', dep)
        if m:
            n = int(m.group(1))
            return None if any(x == n for x, _ in titles) or env.merged_number(n) else f'{dep}: PR #{n} is not merged'
        m = _module_context['re'].fullmatch(r'EXT:(' + _module_context['ID'] + ')', dep)
        if m:
            hits = _module_context['titled'](titles, m.group(1))
            if len(hits) == 1:
                return None
            return f'{dep}: ' + (f'{len(hits)} merged PRs titled ({m.group(1)}) (ambiguous)' if hits
                                 else f'queue task not merged (no merged PR titled ({m.group(1)}))')
        d = by_id.get(dep)
        if d is None:
            return f'unknown dependency {dep!r}'
        if is_done(d):
            return None
        if d['kind'] == 'PR':
            hits = _module_context['titled'](titles, dep)
            if len(hits) > 1:
                return f'{dep} (PR): ambiguous, {len(hits)} merged PRs carry ({dep})'
            op = open_pr_for(dep)
            return f'{dep} (PR) not merged' + (f' (open PR #{op[0]})' if op else '')
        if d['kind'] == 'CHECK':
            return f'{dep} (CHECK) has no plan-completions.tsv line with evidence URL + outcome'
        return f'{dep} (OWNER) has no plan-completions.tsv line citing the owner'

    def deps(s):
        raw = []
        for key in (('depends_on',) if plan.get('execution_policy',{}).get('completion_records') else ('depends_on','depends_on_resolved','serialized_after')):
            v = s.get(key)
            if v is None:
                continue
            if not isinstance(v, list):
                return None
            for x in v:
                raw.append(x.split()[0] if key == 'serialized_after' and isinstance(x, str) and x.split() else x)
        return list(dict.fromkeys(raw)) if all(isinstance(x, str) for x in raw) else None

    # Maintenance must run even when every eligible slice waits on an open holder.
    if env.locks is not None and env.reserve and not agreement_report:
        try:
            if any(_module_context['signal'].getitimer(_module_context['signal'].ITIMER_REAL)):raise _module_context['LockRefused']('maintenance timer already in use')
            def expired(*_):raise _module_context['LockRefused']('lock maintenance deadline exhausted')
            handler=_module_context['signal'].signal(_module_context['signal'].SIGALRM,expired)
            try:
                _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL,1)
                with env.locks.transaction():env.locks.recover()
            finally:
                _module_context['signal'].setitimer(_module_context['signal'].ITIMER_REAL,0);_module_context['signal'].signal(_module_context['signal'].SIGALRM,handler)
            lock_recovery += env.locks.log + ['blocked lock: '+r['path']+' held by '+r['slice_id'] for r in env.locks.blocked]
        except (_module_context['LockRefused'], OSError, ValueError) as error:
            lock_recovery.append('lock maintenance unavailable: '+str(error))
    # lock holders over all open PRs and live claims (case f); two holders of one lock = ambiguous
    lock_holders = {}
    for s in slices:
        for lf in s.get('lock_files') or []:
            lock_holders.setdefault(lf, set())
    for pr in env.open_prs:
        for lf in lock_holders:
            if lf in pr['files'] or pr.get('truncated'):
                lock_holders[lf].add(f'open PR #{pr["number"]}' + (' (file list truncated: fail closed)' if pr.get('truncated') and lf not in pr['files'] else ''))
    claimed_lock_owner = {}
    for cid in claimed:
        for lf in by_id[cid].get('lock_files') or []:
            claimed_lock_owner.setdefault(lf, set()).add(cid)
            lock_holders.setdefault(lf, set()).add(f'claimed slice {cid}')
    lock_violations = [f'{lf}: {len(h)} holders ({", ".join(sorted(h))}) - at most one allowed; new admissions refused'
                       for lf, h in sorted(lock_holders.items()) if len(h) > 1]

    def packet_check(s):
        sid, ps = s['slice_id'], s.get('packet_state')
        if ps not in _module_context['PACKET_STATES']:
            return None, _module_context['packet_request'](request='PLAN_FIX', why=f'packet_state {ps!r} is not one of {_module_context['PACKET_STATES']}')
        src = s.get('packet_source')
        if src:
            if not isinstance(src, str) or not src.startswith('baloot-state/') or '..' in src:
                return None, _module_context['packet_request'](request='PLAN_FIX', why=f'packet_source {src!r} is not under baloot-state/')
            path = env.state / src[len('baloot-state/'):]
        else:
            path = env.state / 'plan-packets' / f'{sid}.md'
        from scope_production.contract import required as scope_required
        if scope_required(s) or s.get('scope_measurement'):
            from scope_production.requests import pending
            try:
                measurement=pending(s,completion.provider if completion else None,env.state)
            except (OSError,ValueError,KeyError,TypeError) as error:
                return None,_module_context['packet_request'](request='PLAN_FIX',packet=str(path),why=str(error))
            if measurement:return None,_module_context['packet_request'](**measurement)
        if not path.is_file():
            return None, _module_context['packet_request'](request='WRITE' if ps == 'TO_WRITE' else 'MATERIALIZE', packet=str(path),
                              why=('no packet file; run AGREEMENT (refresh agreement_inputs, then Claude–Codex debate; '
                                   'agreement producer writes the agreed packet and runs sup/packet-dryrun.sh)'
                                   if ps == 'TO_WRITE' else
                                   'no packet file; write it (exact fields), then run sup/packet-dryrun.sh'))
        try:
            text = path.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as exc:
            return None, _module_context['packet_request'](request='REWRITE', packet=str(path), why=f'packet unreadable: {exc}')
        lines = text.splitlines()
        problems, stale = [], []
        tcs = [l for l in lines if l.startswith('TASK_CODE:')]
        if len(tcs) != 1 or tcs[0][len('TASK_CODE:'):].strip() != sid:
            problems.append(f'TASK_CODE must be exactly one line equal to {sid}')
        for key, value in _module_context['pilot_branches'](sid).items():
            if _module_context['section'](lines, key) != ' '+value:
                problems.append(f'{key} must be exactly one line equal to {value} (pilot-derived from TASK_CODE)')
        obj = s.get('objective')
        objs = [l for l in lines if l.startswith('OBJECTIVE:')]
        if not isinstance(obj, str) or not obj or '\n' in obj:
            problems.append('plan objective is empty or multi-line (plan fix needed)')
        elif len(objs) != 1 or objs[0] != 'OBJECTIVE: ' + obj:
            problems.append('OBJECTIVE line does not equal the plan objective exactly')
        from plan_scope import effective_expected_files
        scope = effective_expected_files(s,completion.provider.owner if completion else None)
        plan_ef = scope['expected_files']
        ef, bad = _module_context['parse_expected'](lines)
        if scope['error']:
            problems.append(scope['error'])
        elif not isinstance(plan_ef, list) or not plan_ef or any(
                not isinstance(p, str) or not _module_context['EXACT_PATH'].fullmatch(p) for p in plan_ef):
            problems.append('plan expected_files is empty or not an exact path set (placeholder); re-measure the plan row')
        elif ef is None or bad:
            problems.append('packet EXPECTED_FILES not exact paths: ' + ', '.join((bad or [])[:5] or ['missing']))
        elif set(ef) != set(plan_ef):
            problems.append('EXPECTED_FILES set differs from the plan: missing ' + str(sorted(set(plan_ef) - set(ef)))
                            + ' extra ' + str(sorted(set(ef) - set(plan_ef))))
        bases = [l[len('MEASURED_BASE:'):].strip() for l in lines if l.startswith('MEASURED_BASE:')]
        if len(bases) != 1 or not _module_context['HEX40'].fullmatch(bases[0]):
            stale.append('MEASURED_BASE must be exactly one 40-hex sha')
        else:
            n = env.merges_since(bases[0])
            if n is None:
                stale.append(f'MEASURED_BASE {bases[0][:8]} is not on origin/main')
            elif n > _module_context['MAX_PACKET_MERGES']:
                stale.append(f'packet base {bases[0][:8]} is {n} merges old (> {_module_context['MAX_PACKET_MERGES']})')
        if problems or stale:
            req = ('AMEND' if ps == 'EXISTING_NEEDS_AMEND' else 'WRITE' if ps == 'TO_WRITE' else 'REWRITE') if problems else 'REMEASURE'
            return None, _module_context['packet_request'](request=req, packet=str(path), why='; '.join(problems + stale), plan_scope=scope)
        h = env.packet_hash(path)
        resolution=s.get('scope_resolution')
        if resolution and (_module_context['hashlib'].sha256(path.read_bytes()).hexdigest()!=resolution['packet_sha256'] or bases[0]!=resolution['base']):
            return None,_module_context['packet_request'](request='REWRITE',packet=str(path),why='packet differs from reviewed scope resolution')
        from packet_receipt import problem as receipt_problem
        error=receipt_problem(env.state,h,path.read_text())
        if error:
            return None, _module_context['packet_request'](request='DRY_RUN', packet=str(path), why=f'no dry-run receipt packet-ok/{h}: {error}; run sup/packet-dryrun.sh')
        agreement = None
        if plan.get('execution_policy', {}).get('packet_agreement') or ps == 'EXISTING_NEEDS_AMEND':
            if env.agreement is None:
                return None, _module_context['packet_request'](request='AMEND' if ps == 'EXISTING_NEEDS_AMEND' else 'AGREEMENT',
                    packet=str(path),why='packet agreement verifier unavailable',stage='agreement',
                    reason_code='AGREEMENT_UNAVAILABLE',source_artifact=sid+'/agreement.md')
            try:
                agreement = env.agreement(s, path, bases[0])
                env.agreement_context[sid] = (dict(s), bases[0])
            except (OSError, ValueError, KeyError, TypeError, _module_context['Fatal']) as error:
                code = (getattr(error,'reason_code',None) or ('AGREEMENT_MISSING' if isinstance(error,FileNotFoundError) else
                        'AGREEMENT_UNAVAILABLE' if isinstance(error,(OSError,_module_context['Fatal'])) else 'AGREEMENT_INVALID'))
                return None, _module_context['packet_request'](request='AMEND' if ps == 'EXISTING_NEEDS_AMEND' else 'AGREEMENT',
                    packet=str(path), why=str(error), stage='agreement',reason_code=code,source_artifact=getattr(error,'source_artifact',sid+'/'+getattr(getattr(error,'artifact',None),'name','agreement.md')))
        return dict(path=path, paths=sorted(set(ef)), hash=h, agreement=agreement, plan_scope=scope), None

    def overlap_holders(s, packet):
        sid, own = s['slice_id'], packet['path']
        rebase = set(s.get('rebase_files') or [])
        check = [p for p in packet['paths'] if p not in rebase]
        holders = []
        for qp, qtext, pats in queue:
            if qp.resolve() == own.resolve() or _module_context['task_code'](qtext) == sid:
                continue  # the slice's own queue packet (case c iii)
            for p in check:
                if p in pats:
                    holders.append(f'{p} <- queued task {_module_context['task_code'](qtext) or "?"} ({qp.name})')
        if holders or not check:
            return holders
        rc, out = env.overlap(sid, check)
        if rc == 0 and 'RESULT: CLEAR' in out:
            return []
        if rc == 3:
            return [l[len('CONFLICT'):].strip() for l in out.splitlines() if l.startswith('CONFLICT')] or ['overlapcheck CONFLICT']
        raise _module_context['Fatal'](f'overlapcheck --self-task {sid} failed (rc={rc}): {out.strip()[-300:]}')

    skipped, packet_requests, waiting_owner, checks_ready, lock_waits, ready_blockers = [], [], [], [], [], []
    admit = None
    agreement_ready = []
    actionable_skips = []
    from plan_next_parts.action_report import skip_action

    def skip(sid, why):
        item=dict(slice_id=sid, reason=why)
        skipped.append(item)
        if skip_action(item):actionable_skips.append(item)

    for s in slices:
        sid, kind = s['slice_id'], s['kind']
        if kind!='OWNER' and hasattr(env,'terminal_problem'):
            terminal=env.terminal_problem(sid)
            if terminal:skip(sid,terminal);continue
        if s.get('scope_resolution_problem'):
            skip(sid,s['scope_resolution_problem'])
            continue
        if s.get('split_children'):
            skip(sid, 'SPLIT_AGGREGATE: only validated children are executable')
            continue
        if s.get('status') not in ('TODO', 'QUEUED'):
            skip(sid, f'status {s.get("status")}')
            continue
        if is_done(s):
            skip(sid, 'DONE')
            continue
        if strict and kind!='OWNER':
            problem=completion.admission_problem(s,new_admission=True,started=env.started | claimed)
            if problem:skip(sid,problem);continue
        gen = [k for k in _module_context['GENERATED_KEYS'] if k in s]
        if gen:
            src = s.get('generated_by') or s.get('mini_replan')
            if (strict and not completion.generated(s)) or (not strict and (not isinstance(src,str) or src not in replan_ok)):
                skip(sid, f'generated slice ({gen[0]}={s.get(gen[0])!r}): no MINI-REPLAN-APPROVED line citing the owner')
                continue
        dl = deps(s)
        if dl is None:
            skip(sid, 'malformed dependency fields')
            continue
        if plan.get('execution_policy',{}).get('completion_records'):
            from owner_requests import conditional_dependencies
            dl = conditional_dependencies(s, getattr(env,'point_answer',lambda sid,point:None))
        unmet = [p for p in (None if s.get('dependency_kinds',{}).get(d)=='READY_FOR_OWNER_MERGE' and
                 getattr(env,'ready_for_owner',lambda sid:False)(d) else dep_problem(d) for d in dl) if p]
        if kind == 'OWNER':
            if not unmet:
                waiting_owner.append(dict(slice_id=sid, title=s.get('title', '')))
            skip(sid, 'OWNER item: never chosen for implementation' + (f' (unmet: {unmet[0]})' if unmet else ' (waiting for the owner)'))
            continue
        if kind == 'CHECK':
            if not unmet:
                checks_ready.append(dict(slice_id=sid, title=s.get('title', '')))
            skip(sid, 'CHECK item: not a PR implementation')
            continue
        op = open_pr_for(sid)
        if op:
            skip(sid, f'open as PR #{op[0]}')
            continue
        if sid in claimed:
            skip(sid, 'claimed by a slot')
            continue
        og = s.get('owner_gate')
        if og and not strict and sid not in gate_met:
            skip(sid, 'owner_gate unmet (no OWNER-GATE-MET line citing the owner)')
            continue
        if unmet:
            skip(sid, 'dependency: ' + '; '.join(unmet))
            continue
        lf = s.get('lock_files') or []
        if not isinstance(lf, list) or not all(isinstance(x, str) for x in lf):
            skip(sid, 'malformed lock_files')
            continue
        held = [f'{x} <- {h}' for x in lf for h in sorted(lock_holders.get(x, ()))]
        if held:
            ready_blockers.append(dict(slice_id=sid,request='BLOCKED',reason_code='LOCK_HELD',details=held))
            lock_waits.append(dict(slice_id=sid,holders=held))
            skip(sid, 'lock held: ' + '; '.join(held))
            continue
        packet, req = packet_check(s)
        if req:
            req['slice_id'] = sid
            packet_requests.append(req)
            skip(sid, f'packet {req["request"]}: {req["why"]}')
            continue
        problems = _module_context['resolved_problems'](plan, s, packet['paths'], env.line_counts, s.get('path_growth'))
        frozen = _module_context['freeze_problem'](plan, sid, env.started | claimed, lambda x: x in by_id and is_done(by_id[x]),
                                env.freeze_exception(sid), env.round3_failed)
        holders = problems + ([frozen] if frozen else []) + overlap_holders(s, packet)
        blocker_code,blocker_severity='READINESS_BLOCKED','WARN'
        if not holders and env.locks is not None:
            try:
                if env.reserve and not agreement_report:
                    paths = env.locks.acquire(sid, lf)
                    env.acquired = [(path, sid, env.locks.now) for path in paths]
                    env.acquired_rows={str(path):_module_context['json'].loads(path.read_bytes()) for path in paths}
                elif any(row['path'] in lf for _, row in env.locks.records()):
                    holders.append('lock held; actual admission must recover/release it before reservation')
            except _module_context['LockRefused'] as error:
                holders.append('lock acquisition refused/escalate: ' + str(error))
            except (OSError,ValueError) as error:
                blocker_code,blocker_severity='LOCK_OBSERVATION_FAILED','CRIT'
                holders.append('lock observation failed: '+str(error))
        if holders:
            ready_blockers.append(dict(slice_id=sid,request='BLOCKED',reason_code=blocker_code,severity=blocker_severity,details=holders))
            skip(sid, 'overlap: ' + '; '.join(holders))
            continue
        if agreement_report:
            agreement_ready.append(dict(slice_id=sid, request='READY'))
            continue  # advisory only: retain read-only lock checks, never reserve or admit
        env.selected_slice = sid
        admit = dict(slice_id=sid, order=s['order'], title=s.get('title', ''), packet=str(packet['path']),
                     packet_hash=packet['hash'], agreement=packet.get('agreement'), expected_files=packet['paths'], lock_files=lf,
                     plan_scope=packet['plan_scope'],
                     rebase_files=s.get('rebase_files') or [], packet_state=s.get('packet_state'),
                     packet_ref=s.get('packet_ref'), risk=s.get('risk'), admission_gate=s.get('admission_gate'),
                     migration=s.get('migration'),
                     claim_line=f'{sid}: {s.get("title", "")}'[:300])
        break

    out = dict(ready_blockers=ready_blockers, actionable_skips=actionable_skips, quarantined_queue=quarantined_queue, lock_waits=lock_waits[:max(1,max_reasons)],lock_wait_total=len(lock_waits),skipped=skipped[:max_reasons], skipped_total=len(skipped), packet_requests=packet_requests,
               waiting_for_owner=waiting_owner, checks_ready=checks_ready, lock_violations=lock_violations,
               lock_recovery=lock_recovery, ambiguous_completions=sorted(set(ambiguous)), ignored_records=ignored, completion_problems=completion.problems if strict else {},
               completion_scope_receipts=completion.scope_receipts if strict else {},
               deferral_effects=completion.deferral_effects() if strict else {})
    if agreement_report:
        order = {s['slice_id']: s['order'] for s in slices}
        pending = sorted(packet_requests + agreement_ready + ready_blockers, key=lambda r: order[r['slice_id']])
        out.update(result='AGREEMENT_REPORT', ready=agreement_ready, first_executable=pending[0] if pending else None)
    elif admit:
        out.update(result='ADMIT', slice=admit)
    elif packet_requests:
        out.update(result='PACKET_REQUEST', slice_id=packet_requests[0]['slice_id'])
    else:
        out.update(result='NONE')
    return out
