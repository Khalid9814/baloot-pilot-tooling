"""Plan chooser coordination; explicit call-time context preserves public dependency seams."""


def check(_module_context, /, now, publish, *, state):
    state = str(state if state is not None else _module_context['S'])
    now=now or _module_context['time'].time()
    sup_path=str(_module_context['Path'](_module_context['__file__']).resolve().parent)
    if sup_path not in _module_context['sys'].path:_module_context['sys'].path.insert(0,sup_path)
    def deps():
        report=_module_context['subprocess'].run(['bash',_module_context['A']+'/sup/host-deps.sh'],capture_output=True,text=True,timeout=20)  # lesson 377: hang guard, not a speed bound (0.5 s failed at load 28)
        if report.returncode:raise ValueError('dependency producer failed')
        remote=_module_context['Path'](state)/'host-deps-sknana.txt'
        return _module_context['deps_alerts'](report.stdout,remote.read_text() if remote.exists() else '',now-remote.stat().st_mtime if remote.exists() else None)
    def agreements():
        from agreement_producer import wait_alerts
        return wait_alerts(state,now)
    readers = [
        ('host-deps',deps),('lessons-text',lambda:_module_context['lessons_alerts'](_module_context['A']+'/rules/standing-lessons.md')),
        ('ledger-chain',_module_context['ledger_alerts']),('enforcement-health',lambda:{**_module_context['plan_alerts'](state), **_module_context['selftest_alerts'](state,now), **_module_context['blocker_alerts'](state,now)}),
        ('agreement-health',agreements),('unread-results',lambda:_module_context['results_alerts'](_module_context['TASKS'],state+'/sup-results-seen')),
        ('nochange-telemetry',lambda:_module_context['nochange_alerts']([_module_context['A']+'/baloot-log.txt',state+'/sknana-log.txt'],_module_context['datetime'].fromtimestamp(now,_module_context['timezone'].utc),state=state))
    ]
    history = _module_context['DeadlineHistory'](_module_context['Path'](state)/'health-deadlines.json')
    result = _module_context['ObservationResult']()
    if history.corrupt:
        result['health-deadline-state'] = ('CRIT', 'health deadline streak state unreadable or malformed; reset')
    for key, reader in readers:
        started = _module_context['time'].monotonic()
        try:
            with _module_context['observation_deadline'](_module_context['HEALTH_GUARDS'][key]):
                rows = _module_context['cached_observation'](state,key,reader,now)
                result.update(rows)
        except (_module_context['ObservationDeadline'], _module_context['subprocess'].TimeoutExpired, TimeoutError) as error:
            result.outcomes[key] = 'unknown'
            prior = _module_context['previous_observation'](state,key)
            result.update(prior)
            result[key+'-observation' if key in prior else key] = _module_context['deadline_alert'](history, key, error, _module_context['time'].monotonic()-started, _module_context['HEALTH_GUARDS'][key])
        except Exception as error:
            result.outcomes[key] = 'unknown'
            prior = _module_context['previous_observation'](state,key)
            result.update(prior)
            history.finish(key, False)
            result[key+'-observation' if key in prior else key] = ('CRIT', f'health observation failed: {type(error).__name__}: {error}')
        else:
            result.outcomes[key] = 'alert' if rows else 'healthy'
            history.finish(key, False)
        if publish:
            publish(dict(result))
    return result


def landed_alerts(_module_context, /, deployment, tooling, live):
    """Attest the running alias independently of whether the pilot is running."""
    from landing import verify_active
    deployment=_module_context['Path'](deployment or _module_context['os'].environ.get('AP3_DEPLOYMENT','/home/khalid/work/ap3-landed'))
    tooling=_module_context['Path'](tooling or '/home/khalid/work/ap3-tooling.git')
    live=_module_context['Path'](live or '/home/khalid/work/baloot-autopilot3')
    try:
        head=_module_context['subprocess'].check_output(['git','--git-dir='+str(tooling),'rev-parse','refs/heads/tooling'],text=True,timeout=10).strip()
        pinned=bool(_module_context['os'].environ.get('AP3_LANDED_GENERATION'))
        verify_active(deployment,head,None if pinned else live,check_aliases=not pinned)
        return {}
    except (OSError,ValueError,KeyError,TypeError,_module_context['subprocess'].SubprocessError) as error:
        return {'landed-generation':('CRIT','live/tooling generation mismatch: '+str(error)[:300])}
