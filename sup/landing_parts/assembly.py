"""Landing assembly; explicit call-time context preserves public dependency seams."""



TOOLING_CLOSURE = (
    'codex-tasks/devtools/common.py', 'codex-tasks/devtools/flutter_machine.py', 'codex-tasks/devtools/gate.py',
    'codex-tasks/devtools/gate_dart_inputs.py', 'codex-tasks/devtools/gate_dart_refs.dart',
    'codex-tasks/devtools/gate_failures.py', 'codex-tasks/devtools/gate_flutter_outputs.py',
    'codex-tasks/devtools/gate_import_refs.cjs', 'codex-tasks/devtools/gate_run_manifest.py',
    'codex-tasks/devtools/gate_slots.py', 'codex-tasks/devtools/gate_slot_run.py', 'codex-tasks/devtools/gate_speed.py',
    'codex-tasks/devtools/gate_test_inputs.py', 'codex-tasks/devtools/gate_workflow_inputs.py',
    'codex-tasks/devtools/gate_workflow_refs.cjs', 'codex-tasks/devtools/mainsync.py',
    'codex-tasks/devtools/overlap-claim-paths.json', 'codex-tasks/devtools/overlap-released-paths.json',
    'codex-tasks/devtools/overlap-retired-claims.json', 'codex-tasks/devtools/overlap-stacks.json',
    'codex-tasks/devtools/overlap_claim_paths.py', 'codex-tasks/devtools/overlap_retirements.py',
    'codex-tasks/devtools/overlapcheck.py', 'codex-tasks/devtools/post_packet.py',
    'codex-tasks/devtools/resource_lifetime.py', 'codex-tasks/devtools/workflow_classification.py',
    'codex-tasks/devtools/workflow_composites.py', 'codex-tasks/devtools/wt.py', 'codex-tasks/conductor/common.py',
    'codex-tasks/conductor/tracker.py',
)


class _CompanionBundle:
    @staticmethod
    def check_companion_bundle(
        root, members=TOOLING_CLOSURE, isolation_inputs=None,
        already_isolated=False, trusted_launcher=None,
    ):
        """Check the captured candidate's full tool closure and import/API contract."""
        import os, subprocess, sys, textwrap
        from pathlib import Path
        if not isinstance(members, tuple) or not members:
            raise ValueError('tooling dependency closure empty')
        root = Path(root)
        for name in members:
            path = root / name
            if not path.is_file():
                raise ValueError('tooling dependency closure missing: ' + name)
            if path.is_symlink():
                raise ValueError('tooling dependency closure invalid type: ' + name)
        tools = root / 'codex-tasks'
        scripts = (
            (textwrap.dedent('''
    import inspect
    import sys
    sys.path.insert(0, sys.argv[1])
    import gate
    import gate_slot_run
    import gate_flutter_outputs
    import gate_speed
    import gate_failures
    import gate_run_manifest
    if not callable(getattr(gate_speed, 'client_or_docs_only', None)):
        raise RuntimeError('gate_speed.client_or_docs_only')
    try:
     inspect.signature(gate_speed.area_skip).bind([], [], None)
    except TypeError as e:
     raise RuntimeError('gate_speed.area_skip') from e
    try:
     inspect.signature(gate_speed.preexisting_on_main).bind({}, None, 0, None, None)
    except TypeError as e:
     raise RuntimeError('gate_speed.preexisting_on_main') from e
    for n in (
     'gate', 'gate_slot_run', 'gate_flutter_outputs', 'gate_speed',
     'gate_failures', 'gate_run_manifest'
    ):
     assert str(sys.modules[n].__file__).startswith(sys.argv[1] + '/')
    '''), str(tools / 'devtools')),
            (textwrap.dedent('''
    import sys
    sys.path[:0] = [sys.argv[1] + '/conductor', sys.argv[1] + '/devtools']
    import markdown_it
    import overlapcheck
    assert str(overlapcheck.__file__).startswith(sys.argv[1] + '/devtools/')
    '''), str(tools)))
        env = dict(os.environ)
        for key in ('PYTHONPATH', 'PYTHONHOME'):
            env.pop(key, None)
        for module in ('yaml', 'jsonschema', 'markdown_it'):
            check = subprocess.run(
                [
                    sys._base_executable,
                    '-B',
                    '-c',
                    'import importlib.util\n'
                    'import sys\n'
                    'sys.exit(importlib.util.find_spec(sys.argv[1]) is None)',
                    module,
                ],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
            )
            if check.returncode:
                raise ValueError('tooling external dependency unavailable: ' + module)
        launcher = Path(trusted_launcher) if trusted_launcher is not None else None
        network_filter = root / 'baloot-autopilot3/sup/test-network-filter.py'
        if (not already_isolated and trusted_launcher is not None and
                (launcher is None or not launcher.is_file() or launcher.is_symlink())):
            raise ValueError('tooling trusted isolated launcher unavailable')
        if not already_isolated and not network_filter.is_file():
            raise ValueError('tooling isolated launcher inputs unavailable')
        if isolation_inputs is None and not already_isolated:
            raise ValueError('tooling isolated launcher inputs unavailable')
        if not already_isolated and launcher is None:
            raise ValueError('tooling trusted isolated launcher unavailable')
        if isolation_inputs is not None:
            env.update(isolation_inputs)
        env.update(
            PILOT_TREE=str(root / 'baloot-autopilot3'),
            PILOT_TEST_TOOLS_ROOT=str(root / 'codex-tasks'),
        )
        for key in (
            'GIT_DIR', 'GIT_WORK_TREE', 'PYTHONPATH', 'PYTHONHOME',
            'PILOT_TEST_ROOT', 'PILOT_TEST_LOG_DIR',
        ):
            env.pop(key, None)
        for script, argument in scripts:
            if already_isolated:
                command = [sys.executable, '-B', '-c', script, argument]
            else:
                command = [
                    'bash',
                    str(launcher),
                    'python3',
                    str(network_filter),
                    sys.executable,
                    '-B',
                    '-c',
                    script,
                    argument,
                ]
            result = subprocess.run(
                command,
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if result.returncode:
                error = result.stderr
                for name in ('client_or_docs_only', 'area_skip', 'preexisting_on_main'):
                    if name in error:
                        raise ValueError('tooling API contract failed: gate_speed.' + name)
                raise ValueError('tooling import/API contract failed: ' + error[-1000:])


check_companion_bundle = _CompanionBundle.check_companion_bundle

def assemble_candidate(_module_context, /, tree, dest):
    """Landing assembly has exactly one source, with no tools-root fallback."""
    manifest=_module_context['checked_companion'](tree)
    expected=dict(manifest['files'])
    for source,target in _module_context['COMPANION_OVERRIDES'].items():
        path=tree/source
        if path.is_file():expected[target]=dict(sha256=_module_context['digest'](_module_context['companion_override_bytes'](path)),executable=bool(path.stat().st_mode & 0o111))
    pilot=_module_context['_copy_candidate'](tree,tree/'companion',dest)
    if _module_context['companion_inventory'](dest/'codex-tasks')!=expected or _module_context['checked_companion'](tree)!=manifest:
        raise ValueError('companion changed during assembly')
    return pilot


def copy_candidate(_module_context, /, tree, tools, dest):
    """Keep the explicit copier seam used by packaging and landing fixtures.

    Landing always passes tree/companion, selecting the validated assembler.
    Other explicit sources remain available for legacy packaging parity tests.
    Neither path discovers or falls back to an installed tools root.
    """
    if _module_context['Path'](tools)==_module_context['Path'](tree)/'companion':return _module_context['assemble_candidate'](tree,dest)
    return _module_context['_copy_candidate'](tree,tools,dest)


def _copy_candidate(_module_context, /, tree, tools, dest):
    pilot = dest/'baloot-autopilot3'
    pilot.mkdir(parents=True)
    names = _module_context['run'](['git','-C',tree,'ls-files','--cached','--others','--exclude-standard','-z']).decode().split('\0')
    for name in filter(None,names):
        if _module_context['pilot_runtime_member'](name):continue
        src = tree/name
        if src.is_symlink() or not src.is_file():
            raise ValueError('candidate member is not a regular file: '+name)
        out = pilot/name
        out.parent.mkdir(parents=True,exist_ok=True)
        _module_context['shutil'].copy2(src,out)
    for name in (*_module_context['RUNTIME_DIRS'],'autoreview'):
        (pilot/name).mkdir(exist_ok=True)
    for name in _module_context['RUNTIME_FILES']:
        (pilot/name).parent.mkdir(parents=True,exist_ok=True)
        (pilot/name).touch(exist_ok=True)
    for directory in _module_context['COMPANION_DIRS']:(dest/'codex-tasks'/directory).mkdir(parents=True)
    for name,path in _module_context['companion_members'](tools).items():
        out=dest/'codex-tasks'/name;out.parent.mkdir(parents=True,exist_ok=True);_module_context['shutil'].copy2(path,out)
    for name,kind in _module_context['COMPANION_RUNTIME'].items():
        out=dest/'codex-tasks'/name
        out.parent.mkdir(parents=True,exist_ok=True)
        if kind=='directory':out.mkdir(exist_ok=True)
        else:out.touch(exist_ok=True)
    for name in _module_context['COMPANION_OUTPUT_DIRS']:(dest/'codex-tasks'/name).mkdir(exist_ok=True)
    # Reviewed companion overrides live in the candidate repository; no live
    # source edits are needed to qualify or deploy them.
    for source,target in _module_context['COMPANION_OVERRIDES'].items():
        source=tree/source
        if source.is_file():
            target=dest/'codex-tasks'/target
            target.unlink(missing_ok=True)
            target.write_bytes(_module_context['companion_override_bytes'](source))
            _module_context['shutil'].copystat(source,target)
    _module_context['seal_candidate_identity'](dest,_module_context['git'](tree,'rev-parse','HEAD'))
    return pilot


def seal_candidate_identity(_module_context, /, root, commit):
    from code_generation import source_generation
    _module_context['save'](root/'generation.json',dict(schema=1,**source_generation(root,commit=commit,readonly=True,qualified=True)))


def check_runtime_entries(_module_context, /, pilot):
    rows=_module_context['json'].loads((pilot/'sup/tests/runtime-entry-inventory.json').read_text())
    declared={row['path'] for row in rows}
    if len(declared)!=len(rows):raise ValueError('duplicate runtime entry inventory')
    for directory in (pilot,pilot/'sup'):
        for path in directory.iterdir():
            if not path.is_file() or path.suffix not in ('.sh','.py') or path.name.startswith(('test-','test_')):continue
            name=path.relative_to(pilot).as_posix()
            if name in _module_context['ENTRY_FENCE_EXCEPTIONS']:continue
            text=path.read_text()
            if name not in declared or ('_ap3_fence(__file__)' if path.suffix=='.py' else '/landed_entry.py') not in text:
                raise ValueError('unfenced runtime CLI entry: '+name)


def check_companions(_module_context, /, root, evidence):
    tools = root/'codex-tasks/devtools'
    for name in _module_context['REQUIRED']:
        if not (tools/name).is_file():
            raise ValueError('missing devtools companion: '+name)
    assembly=root/'baloot-autopilot3/sup/landing_parts/assembly.py'
    if assembly.is_symlink() or not assembly.is_file():
        raise ValueError('tooling dependency closure missing: baloot-autopilot3/sup/landing_parts/assembly.py')
    ast_module=_module_context['ast']
    try:
        tree = ast_module.parse(assembly.read_bytes(), filename=str(assembly))
    except (SyntaxError, RecursionError) as error:
        raise ValueError('tooling dependency closure syntax invalid') from error
    statements = [
        node for node in tree.body
        if isinstance(node, (ast_module.Assign, ast_module.AnnAssign))
        and any(
            isinstance(target, ast_module.Name) and target.id == 'TOOLING_CLOSURE'
            for target in (
                node.targets if isinstance(node, ast_module.Assign) else [node.target]
            )
        )
    ]
    if not statements:
        raise ValueError('tooling dependency closure declaration missing')
    if len(statements) != 1:
        raise ValueError('tooling dependency closure declaration duplicated')
    value = statements[0].value
    if not isinstance(value,ast_module.Tuple) or not all(
            isinstance(item,ast_module.Constant) and type(item.value) is str for item in value.elts):
        raise ValueError('tooling dependency closure declaration invalid')
    try:
        members = ast_module.literal_eval(value)
    except (SyntaxError, ValueError, RecursionError) as error:
        raise ValueError('tooling dependency closure declaration invalid') from error
    if not members:
        raise ValueError('tooling dependency closure declaration empty')
    if len(members) != len(set(members)):
        raise ValueError('tooling dependency closure declaration duplicated')
    candidate_root = root.resolve()
    for name in members:
        relative = _module_context['Path'](name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('tooling dependency closure invalid path: ' + name)
        path = root / relative
        current = root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise ValueError('tooling dependency closure invalid type: ' + name)
        try:
            path.resolve().relative_to(candidate_root)
        except ValueError as error:
            raise ValueError('tooling dependency closure invalid path: ' + name) from error
        if not path.is_file():
            raise ValueError('tooling dependency closure missing: ' + name)
    trusted_members = _module_context['_landing_assembly'].TOOLING_CLOSURE
    if members != trusted_members:
        raise ValueError('tooling dependency closure declaration differs from trusted closure')
    trusted_launcher=_module_context['Path'](_module_context['__file__']).resolve().with_name('test-isolated.sh')
    globals()['check_companion_bundle'](
        root,
        members=members,
        isolation_inputs=_module_context['isolated_host_inputs'](),
        trusted_launcher=trusted_launcher,
    )
    # Resolve imports to local modules first, then installed external packages.
    # The independent mandatory list prevents a missing imported file silently
    # falling back to an unrelated installed module with the same name.
    local = {p.stem for d in _module_context['COMPANION_DIRS'] for p in (root/'codex-tasks'/d).rglob('*.py')}
    for path in tools.rglob('*.py'):
        try:tree = _module_context['ast'].parse(path.read_bytes(), filename=str(path))
        except SyntaxError as error:
            raise ValueError(
                f'candidate companion syntax error: {path.name}:{error.lineno}: {error.msg}'
            ) from error
        except RecursionError as error:
            raise ValueError(f'candidate companion syntax error: {path.name}:1: too many nested statements') from error
        for node in _module_context['ast'].walk(tree):
            modules = [n.name for n in node.names] if isinstance(node,_module_context['ast'].Import) else [node.module] if isinstance(node,_module_context['ast'].ImportFrom) and not node.level else []
            for module in filter(None,modules):
                name=module.split('.')[0]
                if name in local or name=='__future__':continue
                try:found=_module_context['importlib'].util.find_spec(name)
                except (ImportError,ValueError):found=None
                if found is None:raise ValueError(f'missing import {module} from {path.name}')
    # Import the actual assembled gate, checking its late-imported companions and
    # the API that previously remained stale. This never runs a gate/model.
    script='''import inspect,sys
sys.path.insert(0,sys.argv[1])
import gate,gate_slot_run,gate_flutter_outputs,gate_speed,gate_failures,gate_run_manifest
assert callable(gate_speed.client_or_docs_only)
inspect.signature(gate_speed.area_skip).bind([], [], None)
inspect.signature(gate_speed.preexisting_on_main).bind({}, None, 0, None, None)
for name in ('gate','gate_slot_run','gate_flutter_outputs','gate_speed','gate_failures','gate_run_manifest'):
 m=sys.modules[name]
 assert str(m.__file__).startswith(sys.argv[1]+'/'),(name,m.__file__)
'''
    # Importing a candidate is execution. Its top-level code must have the same
    # kernel write boundary and private HOME as the full gate, before promotion.
    env=dict(_module_context['os'].environ, **_module_context['isolated_host_inputs']())
    env.update(PILOT_TREE=str(root/'baloot-autopilot3'),
               PILOT_TEST_TOOLS_ROOT=str(root/'codex-tasks'))
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT','PILOT_TEST_LOG_DIR'):
        env.pop(key,None)
    if not trusted_launcher.is_file() or trusted_launcher.is_symlink():
        raise ValueError('tooling trusted isolated launcher unavailable')
    command=['bash',str(trusted_launcher),'python3',
             str(root/'baloot-autopilot3/sup/test-network-filter.py'),'python3','-B','-c',script,str(tools)]
    result=_module_context['subprocess'].run(command,env=env,capture_output=True,text=True,timeout=120)
    if evidence is not None:
        (evidence/'companions.log').write_text(result.stdout+result.stderr)
    if result.returncode:raise ValueError('isolated companion import/API smoke failed: '+result.stderr[-2000:])
