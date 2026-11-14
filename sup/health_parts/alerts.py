"""Plan chooser alerts; explicit call-time context preserves public dependency seams."""


def ledger_alerts(_module_context, /, run):
    try:
        r = run([_module_context['sys'].executable, _module_context['A'] + "/sup/owner-ledger-chain.py", "verify"], capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            return {}
        why = (r.stdout + r.stderr).strip().splitlines()
        return {"ledger-chain": ("CRIT", f"owner ledger chain verify FAILED (rc={r.returncode}): {(why[-1] if why else '')[:160]}")}
    except (_module_context['subprocess'].TimeoutExpired, TimeoutError):
        raise  # infrastructure latency is classified by the reader boundary
    except Exception as e:  # noqa: BLE001 - fail closed
        return {"ledger-chain": ("CRIT", f"owner ledger chain verify could not run: {type(e).__name__}")}


def persisted_alert(_module_context, /, path):
    """Validate the publisher contract at the persisted-health boundary."""
    try:
        from jsonschema import validate, ValidationError
    except ImportError:
        return 'CRIT','health alert schema validator unavailable: jsonschema'
    try:
        record=_module_context['json'].loads(path.read_text())
        validate(record,dict(type='object',required=['severity','reason'],properties={
            'severity':dict(enum=['WARN','CRIT']),
            'reason':dict(type='string',minLength=1,pattern=r'\S')}))
        return record['severity'],record['reason']
    except (OSError,ValueError,ValidationError):
        return 'CRIT','malformed or unreadable health alert: '+path.name


def plan_alerts(_module_context, /, state, plan):
    root=_module_context['Path'](state);plan=_module_context['Path'](plan or _module_context['TASKS']+'/master-plan.json')
    alerts={}
    recovery=root/'health-recovery.json'
    try:
        if recovery.is_symlink():
            raise ValueError('symlinked recovery receipt')
        report=_module_context['json'].loads(recovery.read_text())
        alerts.update(report['alerts'])
        if _module_context['time'].time()-report['observed']>1200:
            alerts['health-recovery']=('WARN','recovery observation stale; local enforcement checks continue')
    except FileNotFoundError:
        alerts['health-recovery']=_module_context['recovery_unobserved'](root, _module_context['time'].time())
    except (OSError,ValueError,KeyError,TypeError,RecursionError):
        alerts['health-recovery']=('CRIT','recovery observation unreadable; local enforcement checks continue')
    from plan_inputs import quarantine_alerts
    alerts.update(quarantine_alerts(root))
    override=root/'plan-start-override-status.json'
    if override.exists() or override.is_symlink():
        alerts['plan-start-override']=_module_context['persisted_alert'](override)
    marker=root/'enforce-merge-record'
    try:
        if not marker.exists() and not marker.is_symlink():
            alerts['enforcement-merge-record']=('CRIT','UNENFORCED_MERGE_RECORD: staged default pending supervisor live probe')
        elif marker.exists() or marker.is_symlink():
            if marker.is_symlink() or marker.read_text().strip() not in ('enforce','staged'):
                alerts['enforcement-merge-record']=('CRIT','invalid enforce-merge-record marker; merges refused')
            elif marker.read_text().strip()=='staged':
                alerts['enforcement-merge-record']=('CRIT','UNENFORCED_MERGE_RECORD: emergency staged kill switch is set')
    except OSError:alerts['enforcement-merge-record']=('CRIT','unreadable merge-record enforcement marker')
    observe=root/'enforcement-observe-failed'
    if observe.exists() or observe.is_symlink():
        alerts['enforcement-observe-failed']=('CRIT','merge enforcement observation failed; see baloot-log.txt (detection only; candidate gates still enforce)')
    question=root/'enforcement-question-alert.json'
    if question.exists() or question.is_symlink():
        alerts['enforcement-question-delivery']=_module_context['persisted_alert'](question)
    for name,key,severity,prefix,limit in [
        ('enforcement-lock-alert.json','enforcement-blocked-locks','WARN','',1500),
        ('enforcement-outside-merges.json','enforcement-outside-merges','CRIT','outside-slot main movement detected: ',200)]:
        path=root/name
        try:
            if path.exists() or path.is_symlink():
                if path.is_symlink():raise ValueError('symlinked health record')
                alerts[key]=(severity,prefix+path.read_text()[:limit])
        except (OSError,ValueError):alerts[key]=('CRIT','unreadable persisted health record: '+name)
    path=root/'enforcement-plan-alert.json'
    try:
        if path.exists():
            alerts['enforcement-plan']=_module_context['persisted_alert'](path)
        elif not plan.exists():
            lost=(root/'enforcement-plan-installed').exists()
            alerts['enforcement-plan']=('CRIT' if lost else 'WARN','installed plan lost; merges refused' if lost else 'UNINSTALLED_PLAN: plan-dependent gates unavailable; independent gates enforce')
    except (OSError,ValueError,KeyError,TypeError):alerts['enforcement-plan']=('CRIT','unreadable plan enforcement state')
    return alerts


def results_alerts(_module_context, /, tasks_dir, marker):
    files = _module_context['glob'].glob(_module_context['os'].path.join(tasks_dir, "*-result.md"))
    try:
        seen = _module_context['os'].path.getmtime(marker)
    except OSError:
        seen = 0
    new = sorted((f for f in files if _module_context['os'].path.getmtime(f) > seen), key=_module_context['os'].path.getmtime, reverse=True)
    if not new:
        return {}
    names = ", ".join(_module_context['os'].path.basename(f) for f in new[:5])
    return {"unread-results": ("WARN", f"{len(new)} agent result file(s) newer than the supervisor's last read: {names}{' ...' if len(new) > 5 else ''}"
                               f" (read them, then touch {marker})")}


def nochange_alerts(_module_context, /, paths, now, state):
    """Keep historical statistics separate from actionable, observed incidents."""
    try:
        for path in paths:
            if not _module_context['Path'](path).is_file():raise OSError(f'missing log {path}')
        spec=_module_context['importlib'].util.spec_from_file_location('nochange_metrics',_module_context['Path'](_module_context['__file__']).with_name('nochange_metrics.py'))
        module=_module_context['importlib'].util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.collect([_module_context['Path'](p) for p in paths],now)
        alerts=module.alerts(result)
        if state is None:return alerts
        alerts.pop('nochange-owner',None)
        root=_module_context['Path'](state);observation=root/'nochange-owner-observation.json'
        try:
            marker=root/'nochange-owner-since'
            if marker.is_symlink() or not marker.is_file():raise ValueError('rule-start marker missing/unreadable')
            since=marker.stat().st_mtime;epoch=now.timestamp()
            if not 0<since<=epoch:raise ValueError('rule-start marker timestamp invalid/future')
            response=_module_context['subprocess'].run(['gh','pr','list','-R','Khalid9814/baloot-platform','--state','open',
                '--limit','10000','--json','number'],capture_output=True,text=True,timeout=60,check=True)
            if response.returncode:raise ValueError('OPEN PR observation failed')
            opened=_module_context['json'].loads(response.stdout)
            if not isinstance(opened,list) or any(not isinstance(p,dict) or type(p.get('number'))!=int or p['number']<=0 for p in opened):
                raise ValueError('OPEN PR observation malformed')
            opened={str(p['number']) for p in opened}
            recent=module.collect([_module_context['Path'](p) for p in paths],now,hours=(epoch-since)/3600)
            actionable=[]
            for pr,row in recent['by_pr'].items():
                if str(pr) not in opened or row['count']<2:continue
                # Logs remain detection only. Authoritative repair transactions
                # enforce the owner's stop; handled files and mtime cannot resume it.
                try:from . import pr_lifecycle
                except ImportError:import pr_lifecycle
                central=pr_lifecycle.transact(root,int(pr),'state')
                if not central['stopped']:
                    alerts['nochange-owner-observation']=('WARN',f'log detector reports PR #{pr}; central confirmed epoch has {central["count"]} no-change rounds; detection cannot stop work')
                    continue
                cutoff=since;count=central['count']
                actionable.append(str(pr));dest=root/f'ESCALATE-{pr}'
                # Publish without check-then-truncate: preserve concurrent, specific
                # prep/supervisor evidence. The central claim-held stop remains authoritative.
                fd,tmp=_module_context['tempfile'].mkstemp(prefix='.nochange-escalation-',dir=root)
                try:
                    with _module_context['os'].fdopen(fd,'w') as f:
                        f.write(f'{pr} nochange-owner count={count} since={cutoff} logs='+','.join(map(str,paths))+'\n')
                        f.flush();_module_context['os'].fsync(f.fileno())
                    try:_module_context['os'].link(tmp,dest)
                    except FileExistsError:pass
                finally:_module_context['os'].unlink(tmp)
            if actionable:alerts['nochange-owner']=('WARN','OWNER escalation required for PRs: '+', '.join(sorted(actionable)))
            observation.unlink(missing_ok=True)
        except (_module_context['subprocess'].TimeoutExpired, TimeoutError):
            raise
        except (OSError,ValueError,KeyError,TypeError,_module_context['subprocess'].SubprocessError) as exc:
            reason=f'owner no-change observation unavailable: {exc}'
            alerts['nochange-owner-observation']=('WARN',reason)
            observation.write_text(_module_context['json'].dumps(dict(severity='WARN',reason=reason))+'\n')
        return alerts
    except (_module_context['subprocess'].TimeoutExpired, TimeoutError):
        raise
    except Exception as e:  # noqa: BLE001 - observation errors only alert, never gate
        return {'nochange-telemetry':('WARN',f'no-change telemetry unavailable: {e}')}
