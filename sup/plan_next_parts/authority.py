"""Plan chooser authority; explicit call-time context preserves public dependency seams."""


def sha256_file(_module_context, /, p):
    return _module_context['hashlib'].sha256(_module_context['Path'](p).read_bytes()).hexdigest()


def verify_receipt(_module_context, /, path, files):
    try:
        from plan_receipt import snapshot
        raw=snapshot(path)
        if raw.lstrip().startswith(b'{'):
            from plan_receipt import verify, inventory
            from plan_evidence import Provider
            provider=object.__new__(Provider);provider.inputs={};provider.memo={};provider.repo=_module_context['DEF']['repo']
            problems=verify(path,files or inventory(_module_context['PILOT'],_module_context['RECEIPT_FILES']),provider.read,raw=raw)
            if problems and problems[0]=='receipt JSON is too deeply nested':return ['receipt unreadable: '+problems[0]]
            return problems
    except (OSError,ValueError) as error:
        if 'raw' not in locals():return ['receipt unreadable: '+str(error)]
    from plan_legacy_receipt import verify_receipt as legacy_verify
    return legacy_verify(path,files or _module_context['RECEIPT_FILES'],_module_context['CASES'],raw=raw)


def owner_start_override(_module_context, /, plan):
    """Lesson 328 waiver binds approved bytes and the latest chained decisions."""
    from plan_receipt import APPROVED
    from plan_owner import Owner
    if plan.get('_source_sha256') != APPROVED:
        return False
    try:
        marker = _module_context.get('_source_state', _module_context['PILOT'] / 'baloot-state') / 'plan-start-override'
        stamp = (_module_context['_source_file'](marker).decode() if '_source_file' in _module_context else marker.read_text()).split()[0]
        owner = (_module_context['_source_owner'](plan) if '_source_owner' in _module_context else
                 Owner(plan, (_module_context['TASKS'] / 'claude-ledger.md').read_text,
                       (_module_context['TASKS'] / 'owner-answers.chain.tsv').read_text))
        # Two actual OWNER records share this timestamp. Select the exact
        # approval header from the verified blocks rather than an ambiguous ts.
        approvals = [b for _, b in owner.blocks() if b.startswith(
            '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 ')]
        if (len(approvals) != 1 or APPROVED not in approvals[0] or
                'Answer verbatim: «اعتمد الخطة»' not in approvals[0]):
            return False
        owner.current('PLAN-APPROVAL', {}, approvals[0], {})
        block = owner.block('ledger:' + stamp)
        owner.current('PLAN-START-WITHOUT-RECEIPT', {}, block, {})
        return bool(_module_context['re'].fullmatch(r'- ' + _module_context['re'].escape(stamp) +
            r' OWNER chat PLAN-START-WITHOUT-RECEIPT Question: «[^»]+» Answer verbatim: «نعم»', block))
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return False


def packet_owner_source(_module_context, /, plan, source):
    """Owner intent always comes from the existing chained-chat verifier."""
    if not isinstance(source, str) or not source.startswith('ledger:'):
        raise _module_context['Fatal']('owner instruction/resolution must cite chained owner chat; GitHub comments are context only')
    from plan_owner import Owner
    return Owner(plan, (_module_context['TASKS']/'claude-ledger.md').read_text,
                 (_module_context['TASKS']/'owner-answers.chain.tsv').read_text).block(source)


def adoption_problems(_module_context, /, plan):
    if (_module_context['TASKS']/'ADOPTION-IN-PROGRESS').exists() or (_module_context['TASKS']/'ADOPTION-IN-PROGRESS').is_symlink():
        return ['ADOPTION-IN-PROGRESS: supervisor must finish or recover the plan/roadmap transaction']
    if not plan.get('execution_policy', {}).get('roadmap_adoption'):
        return []
    digest = plan.get('roadmap_sha256')
    try:
        if not isinstance(digest, str) or not _module_context['re'].fullmatch(r'[0-9a-f]{64}', digest):
            return ['adopted roadmap digest missing or invalid']
        if _module_context['sha256_file'](_module_context['TASKS']/'roadmap-current.json') != digest:
            return ['installed roadmap-current.json does not match the adopted roadmap digest']
    except OSError as error:
        return ['installed roadmap unreadable: '+str(error)]
    return []


def executable_problems(_module_context, /, plan, receipt, files):
    adoption = _module_context['adoption_problems'](plan)
    if adoption:
        return adoption
    if _module_context['owner_start_override'](plan):
        _module_context['report_owner_start_override'](plan)
        return []
    (_module_context.get('_source_state', _module_context['PILOT']/'baloot-state')/'plan-start-override-status.json').unlink(missing_ok=True)
    # An installed plan cannot select its own trust policy by changing version,
    # receipt_range or receipt syntax. Legacy receipts are inspection fixtures;
    # only the pinned owner-approved contract can authorize actual execution.
    from plan_receipt import executable, inventory, APPROVED
    if plan.get('_source_sha256')!=APPROVED:
        probs=['plan bytes differ from owner-approved v53']
        auth=plan.get('authority');status=auth.get('status') if isinstance(auth,dict) else None
        if not (isinstance(status,str) and status.startswith('APPROVED')):
            probs.append(f'authority.status is not APPROVED ({str(status)[:60]!r})')
        if plan.get('enforcement_status')!='VERIFIED':
            probs.append(f'enforcement_status is {plan.get("enforcement_status")!r}, not VERIFIED')
        return probs
    from plan_receipt import snapshot
    try:raw=snapshot(receipt)
    except (OSError,ValueError) as error:return ['receipt unreadable: '+str(error)]
    from plan_owner import Owner
    from plan_evidence import Provider
    owner=(_module_context['_source_owner'](plan) if '_source_owner' in _module_context else
           Owner(plan,(_module_context['TASKS']/'claude-ledger.md').read_text,(_module_context['TASKS']/'owner-answers.chain.tsv').read_text))
    provider=object.__new__(Provider);provider.inputs={};provider.memo={};provider.repo=_module_context['DEF']['repo']
    return executable(plan,receipt,files or inventory(_module_context['PILOT'],_module_context['RECEIPT_FILES']),owner,_module_context.get('_source_read',provider.read),
        lambda commit:_module_context['subprocess'].run(['git','--git-dir=/home/khalid/work/ap3-tooling.git','cat-file','-e',commit+'^{commit}'],capture_output=True).returncode==0,raw)


def report_owner_start_override(_module_context, /, plan):
    """Lesson 328 is a durable owner decision, reported once per identity."""
    state = _module_context.get('_source_state', _module_context['PILOT']/'baloot-state')
    stamp = (state/'plan-start-override').read_text().split()[0]
    identity = dict(owner_decision=stamp, plan_sha256=plan['_source_sha256'])
    key = _module_context['hashlib'].sha256(_module_context['json'].dumps(identity, sort_keys=True).encode()).hexdigest()
    reason = ('PLAN_STARTED_BY_OWNER_OVERRIDE: no a-z enforcement receipt '
              '(owner 2026-11-11, lesson 328) identity='+key)
    path = state/'plan-start-override-status.json'
    with (state/'.plan-start-override-status.lock').open('a') as lock:
        _module_context['fcntl'].flock(lock, _module_context['fcntl'].LOCK_EX)
        try:
            previous = _module_context['json'].loads(path.read_text())
        except (OSError, ValueError):
            previous = {}
        if isinstance(previous, dict) and previous.get('identity') == key:
            return
        fd, tmp = _module_context['tempfile'].mkstemp(prefix='.plan-start-override-', dir=state)
        try:
            with _module_context['os'].fdopen(fd, 'w') as target:
                _module_context['json'].dump(dict(identity=key, severity='WARN', reason=reason, **identity), target)
                target.write('\n'); target.flush(); _module_context['os'].fsync(target.fileno())
            _module_context['os'].replace(tmp, path)
        finally:
            if _module_context['os'].path.exists(tmp): _module_context['os'].unlink(tmp)
        print('WARN '+reason, file=_module_context['sys'].stderr)
