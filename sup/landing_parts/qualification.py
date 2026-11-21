"""Landing qualification; explicit call-time context preserves public dependency seams."""


def expected_policy(_module_context, /, tree, base):
    candidate=_module_context['json'].loads((tree/'sup/tests/e2e/expected-failures.json').read_text())
    raw=_module_context['subprocess'].run(['git','-C',str(tree),'show',base+':sup/tests/e2e/expected-failures.json'],capture_output=True)
    # Batch 0 bootstraps a fixed reviewed ceiling, never an arbitrary candidate.
    baseline=_module_context['json'].loads(raw.stdout) if raw.returncode==0 else _module_context['BOOTSTRAP_EXPECTED']
    if any(k not in baseline or baseline[k]!=v for k,v in candidate.items()):
        raise ValueError('EXPECTED_FAIL list grew or finding binding changed')
    _module_context['checked_policy'](candidate)
    return candidate


def checked_policy(_module_context, /, policy):
    if not isinstance(policy,dict) or any(k not in _module_context['BOOTSTRAP_EXPECTED'] or _module_context['BOOTSTRAP_EXPECTED'][k]!=v for k,v in policy.items()):
        raise ValueError('unreviewed EXPECTED_FAIL policy')
    return policy


def qualify(_module_context, /, root, evidence, policy, active, *, source_root, trusted_base):
    context=_module_context['qualification_context'](root,source_root,trusted_base)
    before=_module_context['inventory'](root)
    if active is not None:
        transition=_module_context['check_companion_transition'](root/'baloot-autopilot3',active)
        evidence.mkdir(parents=True,exist_ok=True)
        _module_context['save'](evidence/'companion-transition.json',transition)
    _module_context['check_unit_launchers'](root/'baloot-autopilot3/units')
    evidence.mkdir(parents=True,exist_ok=True)
    _module_context['check_companions'](root,evidence)
    env=dict(_module_context['os'].environ, **_module_context['isolated_host_inputs']())
    env.update(PILOT_TREE=str(root/'baloot-autopilot3'),
               PILOT_TEST_TOOLS_ROOT=str(root/'codex-tasks'),PILOT_TEST_LOG_DIR=str(evidence/'private'))
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT'):
        env.pop(key,None)
    env.update(context)
    # The size guard pins worker-certificate provenance to this same exact base.
    env['PILOT_SIZE_BOOTSTRAP_MIGRATION'] = (
        '1' if trusted_base == '42563356326b50907dee6d05d4112430666d5923' else '0')
    _module_context['save'](evidence/'qualification-context.json',context)
    checks=[]
    _module_context['save'](evidence/'checks.json',checks)
    report_path=evidence/'private/e2e-report.json'
    for name,command,timeout in (
        # 7200s: khalidWorks reached ~90% of the suite in 3600s at load 11-17 (owner decision 2026-11-20).
        ('selftest',['bash',str(root/'baloot-autopilot3/sup/selftest.sh')],7200),
        ('e2e',['bash',str(root/'baloot-autopilot3/sup/tests/e2e/run.sh'),str(root/'baloot-autopilot3')],600)):
        if name=='e2e':report_path.unlink(missing_ok=True)
        log=evidence/(name+'.log')
        try:
            with log.open('wb') as out:
                result=_module_context['subprocess'].run(command,stdout=out,stderr=_module_context['subprocess'].STDOUT,env=env,timeout=timeout)
        except _module_context['subprocess'].TimeoutExpired:
            checks.append(dict(name=name,command=command,rc=None,timeout=timeout,log_sha256=_module_context['digest'](log.read_bytes())))
            _module_context['save'](evidence/'checks.json',checks)
            raise
        checks.append(dict(name=name,command=command,rc=result.returncode,log_sha256=_module_context['digest'](log.read_bytes())))
        _module_context['save'](evidence/'checks.json',checks)
        if result.returncode:raise ValueError(f'{name} failed rc={result.returncode}; log={log}')
        if name=='e2e':
            if not report_path.is_file():raise ValueError('e2e did not produce a fresh report')
            checks[-1]['report_file_sha256']=_module_context['digest'](report_path.read_bytes())
            checks[-1]['report_sha256']=_module_context['digest'](_module_context['encoded'](_module_context['json'].loads(report_path.read_text())))
    _module_context['save'](evidence/'checks.json',checks)
    report=_module_context['json'].loads(report_path.read_text())
    if report.get('candidate')!=str((root/'baloot-autopilot3').resolve()):
        raise ValueError('E2E report candidate differs from qualified generation')
    _module_context['validate_report'](report,policy)
    if _module_context['inventory'](root)!=before:raise ValueError('generation changed during qualification')
    return dict(schema=_module_context['SCHEMA'],manifest=before,manifest_sha256=_module_context['digest'](_module_context['encoded'](before)),checks=checks,e2e=report)


def validate_report(_module_context, /, report, policy):
    rows=report['seams']
    if len(rows)!=len(_module_context['E2E_SEAMS']) or {row['name'] for row in rows}!=_module_context['E2E_SEAMS']:
        raise ValueError('E2E seam inventory missing, duplicated or changed')
    if not 0 <= report['seconds'] <= 600:raise ValueError('E2E exceeded runtime budget')
    for row in rows:
        if row['status']=='EXPECTED_FAIL' and (row['name'] not in policy or policy[row['name']]!=row.get('finding')):
            raise ValueError('unauthorized EXPECTED_FAIL: '+row['name'])
        if row['status'] not in ('PASS','EXPECTED_FAIL'):raise ValueError('failed/missing E2E seam: '+row['name'])
        if not row.get('artifacts'):raise ValueError('E2E seam has no handoff evidence: '+row['name'])
