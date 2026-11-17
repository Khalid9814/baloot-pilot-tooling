"""Plan chooser cycling; explicit call-time context preserves public dependency seams."""


def cycling_detector(_module_context, /):
    rounds = _module_context['collections'].defaultdict(list)
    for t, msg in _module_context['events']:
        m = _module_context['re'].match(r"\[(?:sk-)?prep\d+\] fixing PR #(\d+)", msg)
        if m:
            rounds[m.group(1)].append(t)
    for name in _module_context['os'].listdir(_module_context['S']):
        lifecycle_match=_module_context['re'].fullmatch(r'pr-lifecycle-(\d+)\.json',name)
        if lifecycle_match:rounds.setdefault(lifecycle_match[1],[])
        match = _module_context['re'].fullmatch(r'ESCALATE-(\d+)', name)
        if match and 'split-checkpoint' in _module_context['Path'](_module_context['S'], name).read_text():
            rounds.setdefault(match[1], [])
    for pr, ts_ in rounds.items():
        n24 = sum(1 for t in ts_ if _module_context['mins'](t) <= 24 * 60)
        infra = sum(1 for t, msg in _module_context['events'] if _module_context['mins'](t) <= 24 * 60 and _module_context['re'].search(rf"PR #{pr}: last result was infrastructure-only", msg))
        try:
            lim = int(open(_module_context['os'].path.join(_module_context['S'], 'fix-round-limit')).read().strip() or 5)
        except Exception:
            lim = 5
        escalation = _module_context['Path'](_module_context['S'], f'ESCALATE-{pr}')
        try:
            from repair_lifecycle.view import describe
            accounting=describe(_module_context['S'],pr)
        except (OSError,ValueError,TypeError):
            _module_context['alerts'][f"cycling-{pr}"]=("CRIT",f"PR #{pr}: authoritative repair accounting unavailable")
            continue
        split_checkpoint = accounting['split'] or (escalation.is_file() and 'split-checkpoint' in escalation.read_text())
        if n24 < max(3, lim - 2) and not split_checkpoint:
            continue
        state = _module_context['sh'](f"cd /home/khalid/work/baloot-platform && gh pr view {pr} -R Khalid9814/baloot-platform --json state --jq .state 2>/dev/null")
        if state != "OPEN":
            continue
        rev = sum(1 for t, msg in _module_context['events'] if _module_context['mins'](t) <= 24 * 60 and (_module_context['re'].match(rf"AUTOREVIEW #{pr} \w+ CHANGES", msg) or _module_context['re'].search(rf"PR #{pr} sent back for fixing \(review\)", msg) or _module_context['re'].search(rf"PR #{pr} pre-review blocked", msg)))  # lesson 64: pre-review BLOCK is a review cycle
        nochg = sum(1 for t, msg in _module_context['events'] if _module_context['mins'](t) <= 24 * 60 and _module_context['re'].search(rf"PR #{pr} fix round \d+ produced no change", msg))
        try:
            from repair_lifecycle.rounds import current as repair_count
            fc = repair_count(_module_context['S'],pr)
        except (OSError,ValueError,TypeError):
            _module_context['alerts'][f"cycling-{pr}"] = ("CRIT", f"PR #{pr}: authoritative repair accounting unavailable")
            continue
        try:
            from continuation_record import observe as continuation_observe
            from pr_lifecycle import load as lifecycle_load
            lifecycle=lifecycle_load(_module_context['S'],pr)
            continuation=continuation_observe(_module_context['S'],pr,current=fc,cap=lim,
                incident=lifecycle.get('incident_sha256',''))
        except (OSError,ValueError,TypeError,KeyError):
            _module_context['alerts'][f"cycling-{pr}"] = ("CRIT", f"PR #{pr}: continuation authority observation unavailable")
            continue
        try:
            _esc = open(_module_context['os'].path.join(_module_context['S'], f"ESCALATE-{pr}")).read()
        except Exception:
            _esc = ""
        if continuation['exists'] and not continuation['valid']:
            _module_context['incidents'][f'cycling-{pr}']=dict(round=fc,continuation_exists=True,
                continuation_valid=False,continuation_checkpoint=continuation.get('checkpoint'),
                continuation_reason=continuation['reason'],limit=lim,checkpoint=_esc)
            _module_context['alerts'][f"cycling-{pr}"] = ("CRIT", f"PR #{pr}: continuation grant invalid at round {fc}; owner disposition required ({continuation['reason']})")
            continue
        oc=continuation['checkpoint'] if continuation['valid'] else 0
        spent=continuation['spent'] if continuation['valid'] else max(0,fc)
        allowance=continuation['allowance']
        ceiling=continuation['ceiling']
        sev = "CRIT" if split_checkpoint or spent>=allowance else "WARN"
        _module_context['incidents'][f'cycling-{pr}']=dict(round=fc,owner_continue=oc,
            continuation_valid=continuation['valid'],continuation_identity=continuation.get('identity'),
            continuation_ceiling=ceiling,allowance=allowance,spent=spent,limit=lim,checkpoint=_esc)
        _module_context['alerts'][f"cycling-{pr}"] = (sev, f"PR #{pr}: rounds {spent}/{allowance} since last owner decision; ceiling {ceiling}; {n24} fix rounds in 24h ({rev} after independent-review CHANGES, {nochg} with no change, rest gate/env; {infra} infra-only re-runs not counted); "
                                   + (f"limit {allowance} reached: SPLIT per owner rule (lesson 132)" if sev == "CRIT" else "mostly gate/env/no-change: find the shared root cause"))
