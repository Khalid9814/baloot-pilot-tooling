#!/usr/bin/env python3
"""Freeze, qualify, and atomically activate a dependency-complete generation.

Only the supervisor invokes activation. Dry-run never updates refs or live paths.
A crash between ref CAS and activation fails closed; re-running reconciles it.
"""
import argparse
import ast
import configparser
import ctypes
import fcntl
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import shutil
import shlex
import stat
import subprocess
import sys
import tempfile
import time

# Qualification may import sibling modules, but must never dirty its candidate.
sys.dont_write_bytecode = True

SCHEMA = 1
COMPANION_DIRS = ('devtools', 'sknana-tools', 'conductor', 'localci')
# Conductor owns mutable adjacent state; it is snapshotted for imports only.
ALIAS_DIRS = ('devtools', 'sknana-tools', 'localci')
# Preserve these inodes in bootstrap-companions; never archive or move a lock.
# The launcher binds their writable custody over qualified empty placeholders.
COMPANION_RUNTIME = {'localci/.locks': 'directory',
                     'sknana-tools/.cmdlink.sh.safe-edit.lock': 'file'}
COMPANION_OUTPUT_DIRS = ('localci-reports','autoreview','packet-records')
ARCHIVE_TREES = ('devtools/fix-gate-dart-selector-evidence-20261102T095421192160Z',
                 'conductor/evidence')

SERVICE_ENTRIES = ('baloot.sh','prep.sh','baloot-autoreview.sh','governor.py','watchdog.sh',
                   'sup/ci-feedback.sh','sup/main-baseline.sh','sup/owner_telegram.py')
# A user-manager transient job starts outside its submitter's mount namespace.
# It must attest and rebuild runtime custody just like the eight base units.
HELPER_ENTRIES = ('clean-runs.sh','tracker-merge.sh','sup/wake-supervisor.sh',
                  'sup/request-delivery.py','sup/owner-ask.py','sup/github-ask.sh',
                  'sup/plan-reminders.py','sup/sync_dispatch.py','sup/add-lesson.sh','sup/unhold.sh')
ENTRIES = SERVICE_ENTRIES + HELPER_ENTRIES
FENCED_UNITS = ('baloot-autopilot-main','baloot-autopilot-prep@','baloot-autoreview',
                'baloot-governor','baloot-watchdog','baloot-ci-feedback',
                'baloot-main-baseline','baloot-owner-telegram')
# A conservative launch contract, not a general systemd interpreter. Adding a
# directive requires reviewing its effect on bwrap's user/mount capability needs.
# In particular user-manager filesystem sandboxing implicitly enters PrivateUsers;
# RestrictNamespaces/SystemCallFilter can directly deny the launcher's syscalls.
LAUNCH_PROPERTIES = frozenset('''Type ExecStart TimeoutStartSec Environment Nice
CPUWeight IOWeight IOSchedulingClass IOSchedulingPriority KillMode Restart RestartSec
WorkingDirectory UMask NoNewPrivileges StandardOutput StandardError'''.split())
from code_generation import RUNTIME_FILES, RUNTIME_DIRS, pilot_runtime_member
REQUIRED = ('gate.py','overlapcheck.py','gate_slot_run.py','gate_slots.py',
            'gate_flutter_outputs.py','gate_speed.py','gate_failures.py','gate_run_manifest.py',
            'gate_test_inputs.py','gate_workflow_inputs.py','common.py')
E2E_SEAMS = frozenset('''fixture-and-egress plan-slice-plan-next plan-remedy agreement-inputs
debate-two-round-adopt assent-finalization replay-verification dry-run-receipt legacy-queue-scope
queue-receipt plan-admission-handoff two-host-sync phase-a-admission writer-round-verdict
writer-frozen-admission local-gate guarded-push-publication pr-creation-prep-evidence
independent-review ci-judge-large-object-checks transport-consumer-negatives slot-required-objects
merge-record merge-slot-publication postmerge-close-next-slice owner-question-tap-apply-release'''.split())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def encoded(row):
    return json.dumps(row, sort_keys=True, separators=(',', ':')).encode()


def run(args, **kwargs):
    env = dict(os.environ)
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME'):
        env.pop(key, None)
    result = subprocess.run(list(map(str,args)), env=env, capture_output=True, **kwargs)
    if result.returncode:
        raise ValueError(f'command failed rc={result.returncode}: {args!r}: '+result.stderr.decode(errors='replace')[-2000:])
    return result.stdout


def git(tree, *args):
    return run(['git','-C',tree,*args]).decode().strip()


def inventory(root):
    """Every regular generation member, with modes; runtime is never packaged."""
    result = {}
    for path in sorted(Path(root).rglob('*')):
        name = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError('symlink in generation: '+name)
        if path.is_dir():
            continue
        mode = path.stat().st_mode
        if not stat.S_ISREG(mode):
            raise ValueError('nonregular generation member: '+name)
        result[name] = dict(sha256=digest(path.read_bytes()), executable=bool(mode & 0o111))
    return result


def companion_members(tools):
    """The copy contract, pruning archives before even listing their contents."""
    tools=Path(tools)
    members={}
    def failed(error):raise error
    for directory in COMPANION_DIRS:
        src=tools/directory
        if src.is_symlink() or not src.is_dir():
            raise ValueError('missing physical companion directory: '+str(src))
        for parent,dirs,files in os.walk(src,onerror=failed,followlinks=False):
            for name in sorted(dirs+files):
                path=Path(parent)/name;rel=path.relative_to(tools)
                if companion_class(rel) in ('archive','runtime'):
                    if name in dirs:dirs.remove(name)
                    continue
                if path.is_symlink():raise ValueError('companion symlink: '+str(rel))
                if name in files and not mutable_member(Path(*rel.parts[1:])):
                    if not stat.S_ISREG(path.stat().st_mode):raise ValueError('nonregular companion: '+str(rel))
                    members[rel.as_posix()]=path
    heavy=tools/'heavy.sh'
    if heavy.is_symlink():raise ValueError('companion symlink: heavy.sh')
    if heavy.exists():
        if not heavy.is_file():raise ValueError('nonregular companion: heavy.sh')
        members['heavy.sh']=heavy
    return dict(sorted(members.items()))


def companion_inventory(tools):
    return {name:dict(sha256=digest(path.read_bytes()),executable=bool(path.stat().st_mode & 0o111))
            for name,path in companion_members(tools).items()}


def import_companions(tools, target, adjudication, candidates):
    """Reproducible byte-only export; screen the export before repository import.

    Removed archive hashes come from the sealed receipt, never archive contents.
    """
    tools=Path(tools).resolve(strict=True);target=Path(target)
    generation=tools.parent
    receipt=json.loads((generation.parent.parent/'receipts'/(generation.name+'.json')).read_text())
    if (receipt['generation']!=generation.name or
        receipt['manifest_sha256']!=digest(encoded(receipt['manifest'])) or
        digest(encoded(dict(commit=receipt['commit'],manifest=receipt['manifest_sha256'])))!=generation.name):
        raise ValueError('invalid import generation receipt')
    files=companion_inventory(tools)
    baseline={n.removeprefix('codex-tasks/'):r for n,r in receipt['manifest'].items()
              if n.startswith('codex-tasks/') and companion_class(Path(n.removeprefix('codex-tasks/')))!='runtime'}
    removed={n:r for n,r in baseline.items() if n.startswith('conductor/evidence/')}
    if baseline!={**files,**removed}:raise ValueError('import differs beyond reviewed archive removal')
    rows=json.loads(Path(candidates).read_text())
    if len(rows)!=29:raise ValueError('expected exactly 29 adjudicated screening rows')
    manifest=dict(schema=1,source_generation=generation.name,
                  source_identity=json.loads((generation/'generation.json').read_text()),files=files,
                  screening=dict(reference=Path(adjudication).name,sha256=digest(Path(adjudication).read_bytes()),
                                 candidates=rows,gitleaks=[dict(path='localci/pg_provenance.py',line=16,rule='generic-api-key')]),
                  transition=dict(reference='prompt-ci0r2.md: supervisor archive decision; prompt-ci0r3.md: retain fix',
                                  removed=removed,added={},changed={}))
    target.mkdir(parents=True,exist_ok=False)
    try:
        for directory in COMPANION_DIRS:(target/directory).mkdir()
        for name,path in companion_members(tools).items():
            out=target/name;out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,out)
        if companion_inventory(target)!=files or companion_inventory(tools)!=files:
            raise ValueError('companion changed during import')
        save(target/'manifest.json',manifest)
        return manifest
    except BaseException:
        shutil.rmtree(target)
        raise


def checked_companion(tree):
    """Validate the entire candidate tree, including unclassified extra members."""
    root=Path(tree)/'companion'
    if root.is_symlink():raise ValueError('candidate companion must be physical')
    record=root/'manifest.json'
    if record.is_symlink():raise ValueError('companion manifest symlink')
    manifest=json.loads(record.read_text())
    actual=inventory(root);actual.pop('manifest.json',None)
    if manifest.get('schema')!=1 or actual!=manifest['files']:
        raise ValueError('candidate companion manifest mismatch')
    if companion_inventory(root)!=actual:raise ValueError('candidate companion contains excluded members')
    return manifest


def check_companion_transition(tree, active):
    """First landing preserves vendored inputs and verifies candidate overrides."""
    manifest=checked_companion(tree)
    observed=dict(observed_live_generation=active.name,source_generation=manifest['source_generation'])
    if (active/'baloot-autopilot3/companion/manifest.json').is_file():
        return dict(observed,mode='candidate-owned')
    # source_generation is import provenance, not a freshness gate. Other units
    # may land pilot-only changes while preserving these exact companion bytes.
    # Archive hashes remain receipt-only: never open removed evidence contents.
    receipt=json.loads((active.parent.parent/'receipts'/(active.name+'.json')).read_text())
    baseline={n.removeprefix('codex-tasks/'):r for n,r in receipt['manifest'].items()
              if n.startswith('codex-tasks/') and companion_class(Path(n.removeprefix('codex-tasks/')))!='runtime'}
    transition=manifest['transition'];removed=transition['removed']
    overrides=set(COMPANION_OVERRIDES.values())
    expected={**manifest['files'],**removed}
    live=companion_inventory(active/'codex-tasks')
    if (not removed or any(not n.startswith('conductor/evidence/') for n in removed) or
        transition['added'] or transition['changed'] or baseline.keys()!=expected.keys() or
        live.keys()!=manifest['files'].keys() or
        any(row!=expected[name] for name,row in baseline.items() if name not in overrides) or
        any(row!=manifest['files'][name] for name,row in live.items() if name not in overrides)):
        raise ValueError('first companion landing differs beyond reviewed archive removal')
    # Overrides are candidate pilot code, not vendored import bytes. Their live
    # versions may differ, but the assembled targets must match this candidate.
    for source,target in COMPANION_OVERRIDES.items():
        path=tree/source
        if target not in manifest['files'] and not path.exists():continue
        assembled=tree.parent/'codex-tasks'/target
        if (target not in manifest['files'] or path.is_symlink() or not path.is_file() or
            assembled.is_symlink() or not assembled.is_file() or
            assembled.read_bytes()!=path.read_bytes() or
            stat.S_IMODE(assembled.stat().st_mode)!=stat.S_IMODE(path.stat().st_mode)):
            raise ValueError('first companion landing override differs from candidate source: '+target)
    return dict(observed,mode='reviewed-archive-removal',
                companion_inventory_sha256=digest(encoded(manifest['files'])),removed_members=len(removed))


COMPANION_OVERRIDES = {'sup/cmdlink-worker.sh':'sknana-tools/cmdlink.sh',
                       'sup/tests/companion_gate_speed.py':'devtools/gate_speed.py'}


def assemble_candidate(tree, dest):
    """Landing assembly has exactly one source, with no tools-root fallback."""
    manifest=checked_companion(tree)
    expected=dict(manifest['files'])
    for source,target in COMPANION_OVERRIDES.items():
        path=tree/source
        if path.is_file():expected[target]=dict(sha256=digest(path.read_bytes()),executable=bool(path.stat().st_mode & 0o111))
    pilot=_copy_candidate(tree,tree/'companion',dest)
    if companion_inventory(dest/'codex-tasks')!=expected or checked_companion(tree)!=manifest:
        raise ValueError('companion changed during assembly')
    return pilot


def copy_candidate(tree, tools, dest):
    """Keep the explicit copier seam used by packaging and landing fixtures.

    Landing always passes tree/companion, selecting the validated assembler.
    Other explicit sources remain available for legacy packaging parity tests.
    Neither path discovers or falls back to an installed tools root.
    """
    if Path(tools)==Path(tree)/'companion':return assemble_candidate(tree,dest)
    return _copy_candidate(tree,tools,dest)


def _copy_candidate(tree, tools, dest):
    pilot = dest/'baloot-autopilot3'
    pilot.mkdir(parents=True)
    names = run(['git','-C',tree,'ls-files','--cached','--others','--exclude-standard','-z']).decode().split('\0')
    for name in filter(None,names):
        if pilot_runtime_member(name):continue
        src = tree/name
        if src.is_symlink() or not src.is_file():
            raise ValueError('candidate member is not a regular file: '+name)
        out = pilot/name
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,out)
    for name in (*RUNTIME_DIRS,'autoreview'):
        (pilot/name).mkdir(exist_ok=True)
    for name in RUNTIME_FILES:
        (pilot/name).parent.mkdir(parents=True,exist_ok=True)
        (pilot/name).touch(exist_ok=True)
    for directory in COMPANION_DIRS:(dest/'codex-tasks'/directory).mkdir(parents=True)
    for name,path in companion_members(tools).items():
        out=dest/'codex-tasks'/name;out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,out)
    for name,kind in COMPANION_RUNTIME.items():
        out=dest/'codex-tasks'/name
        out.parent.mkdir(parents=True,exist_ok=True)
        if kind=='directory':out.mkdir(exist_ok=True)
        else:out.touch(exist_ok=True)
    for name in COMPANION_OUTPUT_DIRS:(dest/'codex-tasks'/name).mkdir(exist_ok=True)
    # Reviewed companion overrides live in the candidate repository; no live
    # source edits are needed to qualify or deploy them.
    for source,target in COMPANION_OVERRIDES.items():
        source=tree/source
        if source.is_file():
            target=dest/'codex-tasks'/target
            target.unlink(missing_ok=True);shutil.copy2(source,target)
    seal_candidate_identity(dest,git(tree,'rev-parse','HEAD'))
    return pilot


def seal_candidate_identity(root,commit):
    # Evidence producers must not rediscover an installed Git checkout while
    # running from a frozen artifact. Use the same identity as the wire packer,
    # including the read-only modes that activation will install.
    from code_generation import source_generation
    save(root/'generation.json',dict(schema=1,**source_generation(root,commit=commit,readonly=True,qualified=True)))


# All current non-unit CLI entrypoints are reviewed in this inventory. New
# scripts must declare their custody before E2E/qualification can accept them.
ENTRY_FENCE_EXCEPTIONS = frozenset(('sup/landing.py','sup/run-landed.py','sup/landed_entry.py',
    'sup/land.sh','sup/check-landed.sh','sup/test-isolated.sh','sup/selftest.sh',
    'sup/enforcement-selftest.sh','sup/test-network-filter.py','sup/cmdlink-worker.sh'))

def check_runtime_entries(pilot):
    rows=json.loads((pilot/'sup/tests/runtime-entry-inventory.json').read_text())
    declared={row['path'] for row in rows}
    if len(declared)!=len(rows):raise ValueError('duplicate runtime entry inventory')
    for directory in (pilot,pilot/'sup'):
        for path in directory.iterdir():
            if not path.is_file() or path.suffix not in ('.sh','.py') or path.name.startswith(('test-','test_')):continue
            name=path.relative_to(pilot).as_posix()
            if name in ENTRY_FENCE_EXCEPTIONS:continue
            text=path.read_text()
            if name not in declared or ('_ap3_fence(__file__)' if path.suffix=='.py' else '/landed_entry.py') not in text:
                raise ValueError('unfenced runtime CLI entry: '+name)


def check_companions(root, evidence=None):
    tools = root/'codex-tasks/devtools'
    for name in REQUIRED:
        if not (tools/name).is_file():
            raise ValueError('missing devtools companion: '+name)
    # Resolve imports to local modules first, then installed external packages.
    # The independent mandatory list prevents a missing imported file silently
    # falling back to an unrelated installed module with the same name.
    local = {p.stem for d in COMPANION_DIRS for p in (root/'codex-tasks'/d).rglob('*.py')}
    for path in tools.rglob('*.py'):
        try:tree = ast.parse(path.read_bytes(), filename=str(path))
        except SyntaxError as error:raise ValueError(f'candidate companion syntax error: {path.name}:{error.lineno}: {error.msg}') from error
        for node in ast.walk(tree):
            modules = [n.name for n in node.names] if isinstance(node,ast.Import) else [node.module] if isinstance(node,ast.ImportFrom) and not node.level else []
            for module in filter(None,modules):
                name=module.split('.')[0]
                if name in local or name=='__future__':continue
                try:found=importlib.util.find_spec(name)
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
    env=dict(os.environ,PILOT_TREE=str(root/'baloot-autopilot3'),
             PILOT_TEST_TOOLS_ROOT=str(root/'codex-tasks'))
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT','PILOT_TEST_LOG_DIR'):
        env.pop(key,None)
    command=['bash',str(root/'baloot-autopilot3/sup/test-isolated.sh'),'python3',
             str(root/'baloot-autopilot3/sup/test-network-filter.py'),'python3','-B','-c',script,str(tools)]
    result=subprocess.run(command,env=env,capture_output=True,text=True,timeout=120)
    if evidence is not None:
        (evidence/'companions.log').write_text(result.stdout+result.stderr)
    if result.returncode:raise ValueError('isolated companion import/API smoke failed: '+result.stderr[-2000:])


def expected_policy(tree, base):
    candidate=json.loads((tree/'sup/tests/e2e/expected-failures.json').read_text())
    raw=subprocess.run(['git','-C',str(tree),'show',base+':sup/tests/e2e/expected-failures.json'],capture_output=True)
    # Batch 0 bootstraps a fixed reviewed ceiling, never an arbitrary candidate.
    baseline=json.loads(raw.stdout) if raw.returncode==0 else BOOTSTRAP_EXPECTED
    if any(k not in baseline or baseline[k]!=v for k,v in candidate.items()):
        raise ValueError('EXPECTED_FAIL list grew or finding binding changed')
    checked_policy(candidate)
    return candidate


# Immutable reviewed historical ceiling. Removing a candidate exception must not
# retroactively invalidate the still-active generation's qualification receipt.
BOOTSTRAP_EXPECTED = {
    'legacy-queue-scope':'A6-01',
    'queue-receipt':'A6-02',
    'slot-required-objects':'A5-01',
    'writer-frozen-admission':'A6-03',
}


def checked_policy(policy):
    if not isinstance(policy,dict) or any(k not in BOOTSTRAP_EXPECTED or BOOTSTRAP_EXPECTED[k]!=v for k,v in policy.items()):
        raise ValueError('unreviewed EXPECTED_FAIL policy')
    return policy


def qualify(root, evidence, policy, active=None):
    before=inventory(root)
    if active is not None:
        transition=check_companion_transition(root/'baloot-autopilot3',active)
        evidence.mkdir(parents=True,exist_ok=True)
        save(evidence/'companion-transition.json',transition)
    check_unit_launchers(root/'baloot-autopilot3/units')
    evidence.mkdir(parents=True,exist_ok=True)
    check_companions(root,evidence)
    env=dict(os.environ,PILOT_TREE=str(root/'baloot-autopilot3'),
             PILOT_TEST_TOOLS_ROOT=str(root/'codex-tasks'),PILOT_TEST_LOG_DIR=str(evidence/'private'))
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT'):
        env.pop(key,None)
    checks=[]
    save(evidence/'checks.json',checks)
    report_path=evidence/'private/e2e-report.json'
    for name,command,timeout in (
        ('selftest',['bash',str(root/'baloot-autopilot3/sup/selftest.sh')],3600),
        ('e2e',['bash',str(root/'baloot-autopilot3/sup/tests/e2e/run.sh'),str(root/'baloot-autopilot3')],600)):
        if name=='e2e':report_path.unlink(missing_ok=True)
        log=evidence/(name+'.log')
        try:
            with log.open('wb') as out:
                result=subprocess.run(command,stdout=out,stderr=subprocess.STDOUT,env=env,timeout=timeout)
        except subprocess.TimeoutExpired:
            checks.append(dict(name=name,command=command,rc=None,timeout=timeout,log_sha256=digest(log.read_bytes())))
            save(evidence/'checks.json',checks)
            raise
        checks.append(dict(name=name,command=command,rc=result.returncode,log_sha256=digest(log.read_bytes())))
        save(evidence/'checks.json',checks)
        if result.returncode:raise ValueError(f'{name} failed rc={result.returncode}; log={log}')
        if name=='e2e':
            if not report_path.is_file():raise ValueError('e2e did not produce a fresh report')
            checks[-1]['report_file_sha256']=digest(report_path.read_bytes())
            checks[-1]['report_sha256']=digest(encoded(json.loads(report_path.read_text())))
    save(evidence/'checks.json',checks)
    report=json.loads(report_path.read_text())
    if report.get('candidate')!=str((root/'baloot-autopilot3').resolve()):
        raise ValueError('E2E report candidate differs from qualified generation')
    validate_report(report,policy)
    if inventory(root)!=before:raise ValueError('generation changed during qualification')
    return dict(schema=SCHEMA,manifest=before,manifest_sha256=digest(encoded(before)),checks=checks,e2e=report)


def validate_report(report,policy):
    rows=report['seams']
    if len(rows)!=len(E2E_SEAMS) or {row['name'] for row in rows}!=E2E_SEAMS:
        raise ValueError('E2E seam inventory missing, duplicated or changed')
    if not 0 <= report['seconds'] <= 600:raise ValueError('E2E exceeded runtime budget')
    for row in rows:
        if row['status']=='EXPECTED_FAIL' and (row['name'] not in policy or policy[row['name']]!=row.get('finding')):
            raise ValueError('unauthorized EXPECTED_FAIL: '+row['name'])
        if row['status'] not in ('PASS','EXPECTED_FAIL'):raise ValueError('failed/missing E2E seam: '+row['name'])
        if not row.get('artifacts'):raise ValueError('E2E seam has no handoff evidence: '+row['name'])


def verify_active(deployment, tooling, live=None, allow_pending=False,check_aliases=True,allow_sync=False):
    if (deployment/'pending.json').exists() and not allow_pending:
        raise ValueError('interrupted landing transaction; supervisor must reconcile before execution')
    if (deployment/'sync-required.json').exists() and not allow_sync:
        raise ValueError('CRIT landing sync unverified; supervisor must reconcile queued ap3-sync before pilot execution')
    current=deployment/'current'
    if not current.is_symlink():raise ValueError('live generation is not an atomic current symlink; supervisor bootstrap required')
    generation=current.resolve(strict=True)
    if generation.parent!=deployment/'generations':raise ValueError('live generation escapes generation store')
    receipt=json.loads((deployment/'receipts'/(generation.name+'.json')).read_text())
    if receipt.get('schema')!=SCHEMA or receipt.get('manifest_sha256')!=digest(encoded(receipt['manifest'])):
        raise ValueError('invalid landed generation receipt')
    if (receipt.get('generation')!=generation.name or
        digest(encoded(dict(commit=receipt['commit'],manifest=receipt['manifest_sha256'])))!=generation.name):
        raise ValueError('landed generation identity differs from receipt')
    checks=receipt.get('checks',[])
    if len(checks)!=2 or {row['name'] for row in checks}!= {'selftest','e2e'} or any(row['rc']!=0 for row in checks):
        raise ValueError('landed generation lacks both passing gates')
    if next(row for row in checks if row['name']=='e2e').get('report_sha256')!=digest(encoded(receipt['e2e'])):
        raise ValueError('landed E2E report differs from check hash')
    if receipt['commit']!=tooling:raise ValueError('live generation != tooling HEAD')
    if inventory(generation)!=receipt['manifest']:raise ValueError('live tree has uncommitted or unverified changes')
    # This policy is included in the verified immutable generation inventory.
    # A newer candidate may remove seams without rewriting old attestations.
    policy=checked_policy(json.loads((generation/'baloot-autopilot3/sup/tests/e2e/expected-failures.json').read_text()))
    validate_report(receipt['e2e'],policy)
    if live is not None and (not Path(live).is_symlink() or Path(live).resolve()!=generation/'baloot-autopilot3'):
        raise ValueError('live pilot is not the landed generation alias')
    for name,path in (receipt.get('companion_aliases',{}) if check_aliases else {}).items():
        alias=Path(path)
        if not alias.is_symlink() or alias.resolve()!=generation/'codex-tasks'/name:
            raise ValueError('live companion is not the landed generation alias: '+name)
    return generation


def queue_sync(queue,identity):
    queue.mkdir(parents=True,exist_ok=True)
    target=queue/('ap3-land-'+identity+'.cmd')
    temporary=queue/('.ap3-land-'+identity+'.tmp')
    with temporary.open('wb') as out:
        out.write(b'ap3-sync\n');out.flush();os.fsync(out.fileno())
    os.replace(temporary,target)


def mutable_member(path):
    return any(part.endswith(('.pid','.lock','.log','.rlock','.mutex')) or
               '.lock.' in part or part.endswith('.state.json') or part in ('baloot-state','baloot-runs','.locks')
               for part in path.parts)


def issue(kind,path,why,remedy):
    return dict(class_=kind,path=str(path),why=why,remedy=remedy)


class Prerequisites(ValueError):
    def __init__(self,rows):
        self.rows=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in rows]
        super().__init__('bootstrap prerequisites: '+json.dumps(self.rows,sort_keys=True))


def companion_class(relative):
    """Code is the default, including dot directories and node_modules.

    Only reviewed historical evidence, backups, and derived bytecode are archives.
    Unknown mutable members refuse rather than being silently dropped.
    """
    name=relative.as_posix()
    if any(name==p or name.startswith(p+'/') for p in COMPANION_RUNTIME):return 'runtime'
    if any(name==p or name.startswith(p+'/') for p in ARCHIVE_TREES):return 'archive'
    if any('.bak' in p or p.startswith('bak-') or p=='__pycache__' for p in relative.parts):return 'archive'
    if relative.suffix=='.pyc':return 'archive'
    return 'code'


def walk_members(root,errors):
    """Unlike rglob, surface unreadable subdirectories as inventory failures."""
    result=[]
    for directory,dirs,files in os.walk(root,onerror=errors.append):
        for name in sorted(dirs+files):
            path=Path(directory)/name;result.append(path)
            if name in dirs and path.is_symlink():
                errors.append(ValueError('inventory directory symlink: '+str(path)))
    return sorted(result)


def held_lock_inodes():
    # Read-only kernel inventory covers flock, POSIX and OFD locks without
    # acquiring/releasing tools' locks or opening mutable files for writing.
    locks=set()
    for line in Path('/proc/locks').read_text().splitlines():
        match=re.search(r'\b([0-9a-fA-F]+):([0-9a-fA-F]+):(\d+)\b',line)
        if match:locks.add((int(match[1],16),int(match[2],16),int(match[3])))
    return locks


def companion_prerequisites(tools):
    rows=[]
    for name in ALIAS_DIRS:
        directory=tools/name
        if directory.is_symlink() or not directory.is_dir():
            rows.append(issue('companion-layout',directory,'bootstrap companion must be a physical code directory',
                              'Restore a physical code directory from reviewed source before bootstrap.'));continue
        for runtime,kind in COMPANION_RUNTIME.items():
            member=tools/runtime
            if member.parent==directory and member.exists() and ((kind=='directory')!=member.is_dir()):
                rows.append(issue('runtime-type',member,'companion runtime placeholder type differs from custody',
                                  'Supervisor reconciles this runtime path to the reviewed file/directory type while preserving held lock inodes.'))
        errors=[]
        members=walk_members(directory,errors)
        for error in errors:rows.append(issue('companion-inventory',directory,str(error),'Restore complete readable inventory; do not omit directories.'))
        for path in members:
            relative=path.relative_to(tools);kind=companion_class(relative)
            if path.is_symlink():
                rows.append(issue('companion-symlink',path,'bootstrap companion symlink cannot be qualified or relocated safely',
                                  'Review its target; replace with qualified regular source or relocate it manually retaining bytes.'));continue
            if not path.is_dir() and not path.is_file():
                rows.append(issue('companion-special',path,'nonregular companion member',
                                  'Quiesce its owner and explicitly migrate runtime custody outside code.'));continue
            if kind=='archive':
                # One prerequisite per maximal relocation; manifest lists every byte.
                if any(companion_class(parent)=='archive' for parent in relative.parents if parent!=Path('.')):continue
                rows.append(issue('archive-relocation',path,'backup/evidence/cache must be retained outside the code alias',
                                  f'Run bash sup/land.sh --prepare-bootstrap --tools-root {shlex.quote(str(tools))} <candidate>; review the manifest, then supervisor runs the same command with --apply.'))
            elif kind=='code' and mutable_member(path.relative_to(directory)):
                rows.append(issue('unclassified-runtime',path,'mutable companion cannot become a readonly alias',
                                  'Review the writer; add a reviewed runtime bind preserving its inode, or classify historical evidence for retained relocation; rerun both gates.'))
    return rows


def verify_companion_aliases(tools):
    rows=companion_prerequisites(tools)
    if rows:raise Prerequisites(rows)


def archive_inventory(path):
    result={};errors=[]
    members=[path,*walk_members(path,errors)] if path.is_dir() else [path]
    if errors:raise ValueError('incomplete archive inventory: '+str(errors))
    held=held_lock_inodes()
    device=path.stat().st_dev
    for member in members:
        if member.is_symlink():raise ValueError('archive refuses symlink: '+str(member))
        st=member.stat()
        if st.st_dev!=device or os.path.ismount(member):raise ValueError('archive crosses filesystem or mount: '+str(member))
        if (os.major(st.st_dev),os.minor(st.st_dev),st.st_ino) in held:
            raise ValueError('archive member has a held lock; quiesce its writer, never move held runtime: '+str(member))
        rel='.' if member==path else member.relative_to(path).as_posix()
        if stat.S_ISDIR(st.st_mode):result[rel]=dict(type='directory',mode=stat.S_IMODE(st.st_mode))
        elif stat.S_ISREG(st.st_mode):
            with member.open('rb') as stream:
                sha256=hashlib.file_digest(stream,'sha256').hexdigest()
            result[rel]=dict(type='file',mode=stat.S_IMODE(st.st_mode),bytes=st.st_size,sha256=sha256)
        else:raise ValueError('archive refuses nonregular member: '+str(member))
    return result


def prepare_bootstrap(tools,apply=False):
    """No writes by default. Same-filesystem rename with durable resumable intent.

    Runtime members are excluded, even when held. No unlink/copy/delete fallback.
    """
    tools=tools.resolve(strict=True)
    store=tools/'ap3-landed/bootstrap-relocated'
    for parent in (store,store.parent):
        if parent.is_symlink():raise ValueError('archive parent must not be a symlink: '+str(parent))
    rows=companion_prerequisites(tools)
    blockers=[r for r in rows if r['class_']!='archive-relocation']
    items=[]
    for row in rows:
        if row['class_']=='archive-relocation':
            source=Path(row['path']);members=archive_inventory(source)
            items.append(dict(path=source.relative_to(tools).as_posix(),members=members))
    # Resume an interrupted manifest before considering newly arrived backups.
    pending=[]
    if store.exists():
        for manifest in sorted(store.glob('*/manifest.json')):
            if manifest.is_symlink() or manifest.parent.is_symlink():raise ValueError('symlink relocation manifest')
            data=json.loads(manifest.read_text())
            if data.get('state')!='complete':pending.append((manifest,data))
    if len(pending)>1:raise ValueError('multiple pending relocation manifests; supervisor reconciliation required')
    manifest=None
    if pending:
        manifest,data=pending[0]
        if data.get('tools')!=str(tools):raise ValueError('relocation manifest tools mismatch')
        items=data['items']
    else:data=dict(schema=1,tools=str(tools),state='planned',items=items)
    ancestor=store
    while not ancestor.exists():ancestor=ancestor.parent
    for item in items:
        relative=Path(item['path'])
        if relative.is_absolute() or '..' in relative.parts or relative.parts[0] not in ALIAS_DIRS or companion_class(relative)!='archive':
            raise ValueError('unsafe relocation manifest path: '+str(relative))
        source=tools/relative;target=manifest.parent/'members'/relative if manifest else None
        for candidate in (source,target):
            if candidate:
                for ancestor_path in (candidate,*candidate.parents):
                    if ancestor_path.is_symlink():raise ValueError('symlink relocation path: '+str(ancestor_path))
        current=target if target and target.exists() else source
        if archive_inventory(current)!=item['members']:raise ValueError('relocation member changed: '+str(current))
        if current.stat().st_dev!=ancestor.stat().st_dev or os.path.ismount(current):
            raise ValueError('relocation requires same filesystem and no mount: '+str(current))
        if target and target.exists() and source.exists():raise ValueError('relocation source/destination collision: '+str(source))
    files=[r for item in items for r in item['members'].values() if r['type']=='file']
    summary=dict(data,apply=apply,relocations=len(items),files=len(files),bytes=sum(r['bytes'] for r in files),
                 runtime=[dict(path=p,type=t,action='retain inode; writable launcher bind from bootstrap-companions') for p,t in COMPANION_RUNTIME.items()],
                 blockers=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in blockers],archive=str(manifest.parent) if manifest else str(store/'<timestamp>'))
    if apply and blockers:raise Prerequisites(blockers)
    if apply and items:
        fd=os.open(tools,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if manifest is None:
                store.mkdir(parents=True,exist_ok=True)
                folder=Path(tempfile.mkdtemp(prefix=time.strftime('%Y%m%dT%H%M%SZ-',time.gmtime()),dir=store))
                manifest=folder/'manifest.json';save(manifest,data)
            for item in items:
                source=tools/item['path'];target=manifest.parent/'members'/item['path']
                if target.exists():
                    if source.exists() or archive_inventory(target)!=item['members']:raise ValueError('relocation collision or changed archive: '+str(target))
                    continue
                if archive_inventory(source)!=item['members']:raise ValueError('relocation source changed: '+str(source))
                target.parent.mkdir(parents=True,exist_ok=True)
                relocate(source,target)
                # Persist both directory entries before marking complete.
                for parent in (source.parent,target.parent):
                    dfd=os.open(parent,os.O_RDONLY)
                    try:os.fsync(dfd)
                    finally:os.close(dfd)
                if archive_inventory(target)!=item['members']:raise ValueError('relocated bytes changed: '+str(target))
            data['state']='complete';save(manifest,data)
            summary.update(state='complete',archive=str(manifest.parent))
        finally:os.close(fd)
    return summary


def runtime_names(previous):
    return tuple(dict.fromkeys((*RUNTIME_DIRS,'autoreview',*RUNTIME_FILES,
                               *(p.name for p in previous.glob('.prep-[0-9]*.lock')))))


def verify_runtime_device(previous,deployment):
    ancestor=deployment
    while not ancestor.exists():ancestor=ancestor.parent
    device=ancestor.stat().st_dev
    if previous.stat().st_dev!=device or os.path.ismount(previous):
        raise ValueError('bootstrap live directory must share the deployment filesystem and not be a mount')
    for name in runtime_names(previous):
        source=previous/name
        if source.is_symlink():
            raise ValueError('bootstrap runtime symlink requires explicit migration: '+str(source))
        if source.exists() and (source.stat().st_dev!=device or os.path.ismount(source)):
            raise ValueError('bootstrap runtime crosses filesystem or is mounted: '+str(source))
        target=deployment/'runtime'/name
        if source.exists() and (target.exists() or target.is_symlink()):
            raise ValueError('bootstrap runtime destination already exists: '+name)


def fenced_command(command):
    try:words=shlex.split(command)
    except ValueError:return False
    # Only a direct Python launcher invocation is accepted, never a shell
    # wrapper, another Exec command or an arbitrary occurrence in an argument.
    return (len(words)>=4 and words[0]=='/usr/bin/python3' and words[1]=='-B' and
            words[2]=='/home/khalid/work/baloot-autopilot3/sup/run-landed.py' and
            words[3] in ENTRIES and not any(c in command for c in (';', '|', '&', '\n')))


def service_properties(text):
    """Read the reviewed INI subset with the stdlib; retain repeated sections.

    Repeated keys within a section and systemd-only escape syntaxes refuse:
    unsupported syntax must never silently lose a hardening property in smoke.
    """
    result=[]
    for section in re.split(r'(?m)(?=^\[)',text):
        if not section.lstrip().startswith('['):continue
        parser=configparser.ConfigParser(interpolation=None,delimiters=('=',),
                                        empty_lines_in_values=False)
        parser.optionxform=str
        parser.read_string(section)
        if parser.has_section('Service'):
            for key,value in parser.items('Service'):
                if '\\' in value or '\n' in value:
                    raise ValueError('unsupported reviewed service syntax: '+key)
                result.append((key,value))
    return result


def check_unit_launchers(units):
    for unit in FENCED_UNITS:
        path=units/(unit+'.service')
        props=service_properties(path.read_text())
        for key,value in props:
            if key not in LAUNCH_PROPERTIES:
                raise ValueError(f'launcher capability conflict or unreviewed property: {path.name}: {key}={value}; bwrap requires user/mount namespaces')
        commands=[v for k,v in props if k=='ExecStart']
        if len(commands)!=1 or not fenced_command(commands[0]):
            raise ValueError('invalid fenced ExecStart: '+path.name)
        entry=shlex.split(commands[0])[3]
        if entry!=SERVICE_ENTRIES[FENCED_UNITS.index(unit)]:
            raise ValueError('unit launcher entry mismatch: '+path.name)
        if entry=='sup/owner_telegram.py':
            values=dict(props)
            if values.get('NoNewPrivileges')!='yes' or values.get('UMask')!='0077':
                raise ValueError('owner launcher requires NoNewPrivileges=yes and UMask=0077')


def references_tree(text):
    if text.lstrip().startswith(('Description=','Documentation=')):return False
    # Boundary-aware: proxy-relay, codex-tasks itself and physical conductor code
    # are independent. Direct references to mutable conductor data still refuse.
    roots=r'(?:baloot-autopilot3|codex-tasks/(?:devtools|sknana-tools|localci|heavy\.sh))'
    if re.search(r'(?<![\w.-])'+roots+r'(?![\w-])',text):return True
    # Cron/shell commands may cd to the physical tools root before naming an
    # alias relatively. Independent proxy/dispatcher paths remain exempt.
    if 'codex-tasks' in text and re.search(r'(?<![\w.-])(?:devtools|sknana-tools|localci|heavy\.sh)(?![\w-])',text):return True
    # Consume path tokens, never shell punctuation. Keep physical conductor code
    # independent while fencing direct mutable data (including bare ACTIONS).
    for member in re.findall(r'(?<![\w.-])codex-tasks/conductor/([\w./-]+)(?![\w-])',text):
        path=Path(member)
        if mutable_member(path) or 'ACTIONS' in path.parts or path.suffix.lower() in ('.json','.yaml','.yml','.md'):return True
    return False


def reference_prerequisites(services,cron_root,user_crontab):
    rows=[]
    def add(kind,path,why,remedy):rows.append(issue(kind,path,why,remedy))
    for root in (services,cron_root):
        if not root.is_dir():add('inventory',root,'missing service/cron inventory directory','Supply the complete actual readable inventory directory.')
    for unit in FENCED_UNITS:
        if not (services/(unit+'.service')).is_file():
            add('missing-unit',unit,'missing fenced service','Install reviewed units/'+unit+'.service while paused; systemctl --user daemon-reload.')
    seen=set();errors=[];members=walk_members(services,errors)
    for error in errors:add('inventory',services,str(error),'Supply a complete readable service inventory without directory symlinks.')
    def unit_name(path):
        return next((p.name[:-2] for p in path.parents if p.name.endswith('.service.d')),path.name)
    groups={}
    for path in members:
        if path.suffix in ('.service','.conf') and path.is_file():
            try:
                lines=[line.strip() for line in path.read_text().replace('\\\n',' ').splitlines()
                       if line.strip() and not line.lstrip().startswith(('#',';'))]
                groups.setdefault(unit_name(path),[]).extend(lines)
            except (OSError,UnicodeError):pass  # reported in the full pass below
    related={u+'.service' for u in FENCED_UNITS}
    for name,lines in groups.items():
        if any(references_tree(line) for line in lines):related.add(name)
        working_dirs=[line.split('=',1)[1].lstrip('-') for line in lines if line.startswith('WorkingDirectory=')]
        for line in lines:
            if not line.startswith('Exec') or '=' not in line:continue
            try:words=shlex.split(line.split('=',1)[1])
            except ValueError:words=[]
            if any(references_tree(os.path.normpath(str(Path(wd)/word))) for wd in working_dirs for word in words if not word.startswith(('/','-'))):related.add(name)
    for path in members:
        if not path.is_file() or path.suffix not in ('.service','.conf'):continue
        try:
            real=path.resolve(strict=True)
            if real in seen:continue
            seen.add(real)
            lines=[line.strip() for line in path.read_text().replace('\\\n',' ').splitlines()
                   if line.strip() and not line.lstrip().startswith(('#',';'))]
        except (OSError,UnicodeError) as error:
            add('inventory',path,str(error),'Supply readable complete service inventory.');continue
        # Resolve relative command dependencies beneath WorkingDirectory. This
        # catches `WorkingDirectory=.../codex-tasks; ExecStart=bash devtools/x`
        # without treating conductor/dispatcher.py as aliased code.
        working=next((line.split('=',1)[1].lstrip('-') for line in lines if line.startswith('WorkingDirectory=')),None)
        working_dirs=[working] if working else [line.split('=',1)[1].lstrip('-') for line in groups.get(unit_name(path),[]) if line.startswith('WorkingDirectory=')]
        for working in working_dirs:
            for line in list(lines):
                if line.startswith('Exec'):
                    try:words=shlex.split(line.split('=',1)[1])
                    except ValueError:words=[]
                    lines.extend(os.path.normpath(str(Path(working)/word)) for word in words if not word.startswith(('/','-')))
        commands=[line.split('=',1)[1] for line in lines if line.startswith('Exec') and '=' in line]
        required=path.name.removesuffix('.service') in FENCED_UNITS
        parent_unit=next((p.name[:-2] for p in path.parents if p.name.endswith('.service.d')),None)
        relevant=required or parent_unit in related or any(references_tree(line) for line in lines)
        if relevant and (required or parent_unit in related or any(fenced_command(command) for command in commands)):
            try:
                for key,value in service_properties(path.read_text()):
                    if key not in LAUNCH_PROPERTIES:
                        add('launcher-capability',path,'bwrap namespace capability conflict or unreviewed property: '+key,
                            'Use the reviewed base unit; keep filesystem hardening in the launcher so user systemd does not enter an implicit user namespace.')
            except (configparser.Error,ValueError) as error:
                add('launcher-capability',path,str(error),'Fold unsupported directives into a reviewed base unit and rerun both gates.')
        if path.suffix=='.conf' and commands and relevant:
            add('exec-override',path,'service Exec override must be reviewed',
                'Fold Exec directives into the reviewed base unit; retain the old drop-in outside systemd inventory; daemon-reload while paused.')
        elif (required or any(references_tree(line) for line in lines)) and not (parent_unit=='baloot-owner-telegram.service' and path.name=='write-paths.conf'):
            if not commands or not all(fenced_command(command) for command in commands):
                add('unfenced-unit',path,'unfenced service reference',
                    'Install the corresponding reviewed fenced base unit from candidate units/ while paused and daemon-reload; for extra dependencies review a fenced launcher before bootstrap.')
        if parent_unit=='baloot-owner-telegram.service' and any(line.startswith('ReadWritePaths=') and 'baloot-autopilot3/' in line for line in lines):
            add('obsolete-write-paths',path,'drop-in grants writes to generation placeholders',
                'Install reviewed units/baloot-owner-telegram.service granting ap3-landed/runtime (including baloot-log.txt and .prep-claim.lock); retain write-paths.conf outside systemd inventory and daemon-reload while paused.')
    cron=[]
    try:
        if user_crontab is None:
            result=subprocess.run(['crontab','-l'],capture_output=True,text=True)
            if result.returncode and 'no crontab for' not in result.stderr.lower():
                add('cron-inventory','user crontab','cannot inventory user crontab',
                    'Supervisor exports complete crontab -l to a readable file (empty only if no crontab exists); rerun with --user-crontab /absolute/export.')
            else:cron.append(('user crontab',result.stdout))
        else:cron.append((str(user_crontab),user_crontab.read_text()))
    except OSError as error:add('cron-inventory',user_crontab or 'user crontab',str(error),'Provide a complete readable supervisor-exported --user-crontab.')
    errors=[];paths=[cron_root/'crontab']
    for path in cron_root.glob('cron.*'):
        if path.is_dir():paths.extend(walk_members(path,errors))
        else:paths.append(path)
    for error in errors:add('cron-inventory',cron_root,str(error),'Supply a complete readable cron inventory.')
    for path in sorted(paths):
        if path.is_file():
            try:cron.append((str(path),path.read_text()))
            except (OSError,UnicodeError) as error:add('cron-inventory',path,str(error),'Make the full cron inventory readable; do not omit entries.')
    for name,text in cron:
        for number,line in enumerate(text.splitlines(),1):
            if not line.lstrip().startswith('#') and references_tree(line):
                add('unfenced-cron',str(name)+':'+str(number),'unfenced cron reference',
                    'Supervisor migrates this pilot/aliased-code dependency to a reviewed fenced unit while paused; retain original cron entry in audit evidence.')
    return rows


def verify_references(services,cron_root,user_crontab):
    rows=reference_prerequisites(services,cron_root,user_crontab)
    if rows:raise Prerequisites(rows)


def bootstrap_prerequisites(tree,live,base,deployment,services,companions,cron_root,user_crontab=None):
    rows=[]
    def check(kind,path,fn,remedy):
        try:fn()
        except (OSError,ValueError,subprocess.SubprocessError) as error:rows.append(issue(kind,path,str(error),remedy))
    if live.is_symlink() or not live.is_dir() or (deployment/'current').exists():
        rows.append(issue('bootstrap-layout',live,'bootstrap requires the original live directory and no current generation',
                          'Use normal landing for an existing generation; otherwise supervisor reconciles the retained bootstrap transaction.'))
    if live.is_dir():
        # Per-member checks collect every runtime collision/symlink/device issue.
        ancestor=deployment
        while not ancestor.exists():ancestor=ancestor.parent
        device=ancestor.stat().st_dev
        for name in ('',*runtime_names(live)):
            source=live/name;target=deployment/'runtime'/name
            if source.is_symlink() or (source.exists() and (source.stat().st_dev!=device or os.path.ismount(source))) or (name and source.exists() and (target.exists() or target.is_symlink())):
                rows.append(issue('runtime-layout',source,'bootstrap runtime symlink/crosses filesystem or is mounted/destination already exists',
                                  'Supervisor explicitly reconciles runtime custody on the deployment filesystem, preserving lock inodes; do not copy or unlink held locks.'))
    check('companion-inventory',companions,lambda:rows.extend(companion_prerequisites(companions)),'Restore complete readable physical companion directories.')
    if not (companions/'conductor').is_dir():rows.append(issue('companion-layout',companions/'conductor','missing companion directory','Restore the complete physical conductor directory; it remains writable and is never aliased.'))
    ancestor=deployment
    while not ancestor.exists():ancestor=ancestor.parent
    for name in (*ALIAS_DIRS,'heavy.sh'):
        path=companions/name
        if path.exists() and (path.stat().st_dev!=ancestor.stat().st_dev or os.path.ismount(path)):
            rows.append(issue('companion-device',path,'companion alias exchange requires same filesystem and no mount',
                              'Supervisor reconciles the code-directory/deployment filesystem arrangement while preserving runtime lock custody before bootstrap.'))
    heavy=companions/'heavy.sh'
    if heavy.is_symlink() or (heavy.exists() and not heavy.is_file()):rows.append(issue('companion-layout',heavy,'heavy.sh must be regular reviewed code','Restore the reviewed regular heavy.sh before bootstrap.'))
    check('reference-inventory',services,lambda:rows.extend(reference_prerequisites(services,cron_root,user_crontab)),'Provide complete readable service and cron inventories.')
    def live_diff():
        common=git(tree,'rev-parse','--path-format=absolute','--git-common-dir')
        prefix=['git','--git-dir='+common,'--work-tree='+str(live)]
        result=subprocess.run(prefix+['diff','--name-only',base,'--'],capture_output=True,text=True)
        if result.returncode:raise ValueError('cannot inventory live tracked changes: '+result.stderr)
        for name in result.stdout.splitlines():rows.append(issue('live-tracked-change',live/name,'live tree has uncommitted tracked changes from tooling HEAD',
            'Supervisor retains held edits as audit evidence and ports them to their assigned candidate batch, then restores this path to tooling HEAD while paused.'))
        for name in run(prefix+['ls-files','--others','--exclude-standard']).decode().splitlines():
            rows.append(issue('live-untracked-change',live/name,'live tree has uncommitted/untracked changes',
                              'Supervisor retains this member outside the live source tree and includes executable changes in a reviewed candidate batch.'))
    check('live-inventory',live,live_diff,'Provide a complete readable live source inventory against tooling HEAD.')
    for path in (deployment/'bootstrap-previous',*[deployment/'bootstrap-companions'/n for n in (*ALIAS_DIRS,'heavy.sh')]):
        if path.exists() or path.is_symlink():rows.append(issue('bootstrap-backup',path,'bootstrap backup already exists','Supervisor reconciles the retained transaction; never overwrite or delete its backup.'))
    for row in rows:
        if row['class_']=='archive-relocation':row['remedy']=row['remedy'].replace('<candidate>',shlex.quote(str(tree)))
        if row['class_']=='unfenced-unit' and Path(row['path']).name in {u+'.service' for u in FENCED_UNITS}:
            row['remedy']=f"While paused, retain the installed unit outside systemd inventory, install {tree/'units'/Path(row['path']).name}, then run systemctl --user daemon-reload."
    return rows


def verify_bootstrap(*args,**kwargs):
    rows=bootstrap_prerequisites(*args,**kwargs)
    if rows:raise Prerequisites(rows)


def relocate(source,target):
    # Linux no-replace rename: a concurrent destination can never be overwritten.
    libc=ctypes.CDLL('libc.so.6',use_errno=True)
    libc.renameat2.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    if libc.renameat2(-100,os.fsencode(source),-100,os.fsencode(target),1):
        raise OSError(ctypes.get_errno(),'retained relocation failed (no overwrite)',str(source))


def exchange(left,right):
    libc=ctypes.CDLL('libc.so.6',use_errno=True)
    libc.renameat2.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    if libc.renameat2(-100,os.fsencode(left),-100,os.fsencode(right),2):
        raise OSError(ctypes.get_errno(),'atomic directory/symlink exchange failed')


def finish_bootstrap(deployment,live,companion_aliases=None):
    previous=deployment/'bootstrap-previous'
    if companion_aliases and 'conductor' in companion_aliases:
        raise ValueError('mutable conductor must never become a readonly alias')
    if not live.is_symlink():
        verify_runtime_device(live,deployment)
        if not previous.is_symlink():previous.symlink_to(deployment/'current/baloot-autopilot3')
        exchange(live,previous)
    if live.resolve()!= (deployment/'current/baloot-autopilot3').resolve():raise ValueError('bootstrap alias differs')
    runtime=deployment/'runtime';runtime.mkdir(exist_ok=True)
    for name in runtime_names(previous):
        source=previous/name;target=runtime/name
        if source.exists():
            if target.exists():raise ValueError('bootstrap runtime destination already exists: '+name)
            target.parent.mkdir(parents=True,exist_ok=True)
            os.replace(source,target)
    for name,path in (companion_aliases or {}).items():
        alias=Path(path);target=deployment/'current/codex-tasks'/name
        if alias.is_symlink() and alias.resolve()==target.resolve():continue
        backup=deployment/'bootstrap-companions'/name;backup.parent.mkdir(exist_ok=True)
        if backup.is_symlink():
            if backup.readlink()!=target:raise ValueError('companion bootstrap exchange intent differs: '+name)
        elif backup.exists():raise ValueError('companion bootstrap backup already exists: '+name)
        else:backup.symlink_to(target)
        exchange(alias,backup)


def activate(root, receipt, deployment, tree, base, head, evidence=None, sync_queue=None,bootstrap_live=None,companion_aliases=None,require_sync=False,superseded_sync=None):
    generations=deployment/'generations';generations.mkdir(parents=True,exist_ok=True)
    receipts=deployment/'receipts';receipts.mkdir(exist_ok=True)
    identity=digest(encoded(dict(commit=head,manifest=receipt['manifest_sha256'])))
    target=generations/identity
    if target.exists():
        if inventory(target)!=receipt['manifest']:raise ValueError('existing generation differs from verified manifest')
    else:
        temporary=Path(tempfile.mkdtemp(prefix='.install-',dir=generations))
        shutil.copytree(root,temporary,dirs_exist_ok=True)
        if inventory(temporary)!=receipt['manifest']:raise ValueError('installed generation differs from verified manifest')
        # Removing write bits closes accidental edit activation. Exec pins a
        # resolved generation, so swapping current cannot mix an active process.
        for p in temporary.rglob('*'):
            p.chmod(p.stat().st_mode & ~0o222)
        temporary.chmod(0o555)
        os.replace(temporary,target)
    if companion_aliases is None and (deployment/'current').is_symlink():
        old=(deployment/'current').resolve().name
        companion_aliases=json.loads((receipts/(old+'.json')).read_text()).get('companion_aliases',{})
    if superseded_sync is not None:
        if not require_sync or json.loads((deployment/'sync-required.json').read_text())!=superseded_sync:
            raise ValueError('outstanding sync changed before supersession')
        receipt['superseded_sync']=superseded_sync
        save(deployment/'sync-queue'/(superseded_sync['generation']+'-superseded-by-'+identity+'.json'),dict(requirement=superseded_sync,superseded_by=identity,commit=head))
    receipt.update(commit=head,previous=base,generation=identity,landed_at=time.time(),companion_aliases=companion_aliases or {})
    if evidence is not None:
        target_evidence=deployment/'qualification'/identity
        target_evidence.mkdir(parents=True,exist_ok=True)
        for name in ('selftest.log','e2e.log'):
            shutil.copy2(evidence/name,target_evidence/name)
        shutil.copy2(evidence/'private/e2e-report.json',target_evidence/'e2e-report.json')
    save(receipts/(identity+'.json'),receipt)
    # Journal before CAS: interruption cannot be mistaken for a qualified active
    # generation. check-landed refuses until current and tooling agree.
    sync_queue=sync_queue or deployment/'commands'
    save(deployment/'pending.json',dict(previous=base,commit=head,generation=identity,sync_queue=str(sync_queue),bootstrap_live=str(bootstrap_live) if bootstrap_live else None,companion_aliases=companion_aliases or {},require_sync=require_sync,previous_sync=superseded_sync))
    # Sync intent is durable before activation, so a crash cannot lose it.
    (deployment/'sync-queue').mkdir(exist_ok=True)
    save(deployment/'sync-queue'/(identity+'.json'),dict(command='ap3-sync',generation=identity,commit=head))
    if require_sync:save(deployment/'sync-required.json',dict(generation=identity,commit=head,queued_at=time.time()))
    git(tree,'update-ref','refs/heads/tooling',head,base)
    temporary=deployment/('.current-'+str(os.getpid()))
    temporary.symlink_to(Path('generations')/identity)
    os.replace(temporary,deployment/'current')
    if bootstrap_live:finish_bootstrap(deployment,bootstrap_live,companion_aliases)
    verify_active(deployment,head,allow_pending=True,allow_sync=True)
    # The worker may consume a visible command immediately. Lift only the
    # activation journal first; sync-required continues fencing pilot bodies.
    if require_sync:(deployment/'pending.json').unlink()
    queue_sync(sync_queue,identity)
    if not require_sync:(deployment/'pending.json').unlink()
    return identity


def recover_pending(deployment,tree,head,live):
    path=deployment/'pending.json'
    row=json.loads(path.read_text())
    import re
    if not re.fullmatch('[0-9a-f]{64}',row.get('generation','')):raise ValueError('invalid interrupted generation identity')
    if row['commit']!=head:raise ValueError('pending landing belongs to another candidate commit')
    current=git(tree,'rev-parse','refs/heads/tooling')
    if current==row['previous']:
        # No ref promotion happened. Keep the qualified old generation active
        # and require a new qualification for a later attempt.
        verify_active(deployment,current,live,allow_pending=True,allow_sync=True)
        if (deployment/'sync-required.json').exists():
            requirement=json.loads((deployment/'sync-required.json').read_text())
            if requirement.get('generation')==row['generation']:
                if row.get('previous_sync'):save(deployment/'sync-required.json',row['previous_sync'])
                else:(deployment/'sync-required.json').unlink()
        path.unlink();return False
    if current!=head:raise ValueError('tooling moved beyond interrupted landing; manual reconciliation required')
    target=deployment/'generations'/row['generation']
    receipt=json.loads((deployment/'receipts'/(row['generation']+'.json')).read_text())
    if (receipt.get('commit')!=head or receipt.get('generation')!=row['generation'] or
        receipt.get('manifest_sha256')!=digest(encoded(receipt['manifest'])) or
        digest(encoded(dict(commit=head,manifest=receipt['manifest_sha256'])))!=row['generation'] or
        inventory(target)!=receipt['manifest']):raise ValueError('interrupted generation is corrupt')
    checks=receipt.get('checks',[])
    if len(checks)!=2 or {r['name'] for r in checks}!= {'selftest','e2e'} or any(r['rc']!=0 for r in checks):raise ValueError('interrupted generation lacks passing gates')
    if next(row for row in checks if row['name']=='e2e').get('report_sha256')!=digest(encoded(receipt['e2e'])):
        raise ValueError('landed E2E report differs from check hash')
    validate_report(receipt['e2e'],BOOTSTRAP_EXPECTED)
    temporary=deployment/('.current-recover-'+str(os.getpid()));temporary.symlink_to(Path('generations')/row['generation'])
    os.replace(temporary,deployment/'current')
    if row.get('bootstrap_live'):finish_bootstrap(deployment,Path(row['bootstrap_live']),row.get('companion_aliases'))
    verify_active(deployment,head,live,allow_pending=True,allow_sync=True)
    if row.get('require_sync'):path.unlink()
    queue_sync(Path(row['sync_queue']),row['generation'])
    if not row.get('require_sync'):path.unlink()
    return True


def wait_sync(deployment,identity,queue,timeout=240):
    """Success requires delivered worker output AND its fenced runtime receipt."""
    from sync_result import success
    required=json.loads((deployment/'sync-required.json').read_text())
    if required['generation']!=identity:raise ValueError('CRIT sync requirement belongs to another generation')
    generation=deployment/'generations'/identity
    expected=json.loads((generation/'generation.json').read_text())['generation']
    output=queue/('ap3-land-'+identity+'.out')
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        if output.is_file():
            rows=[json.loads(line[len('SYNC-RESULT: '):]) for line in output.read_text().splitlines() if line.startswith('SYNC-RESULT: ')]
            if len(rows)!=1:raise ValueError('CRIT queued ap3-sync has missing/duplicate result: '+str(output))
            row=rows[0]
            if not success(row,expected):
                raise ValueError('CRIT queued ap3-sync failed or mismatched: '+str(row.get('reason','invalid receipt'))+'; '+str(output))
            delivered=json.loads((deployment/'runtime/baloot-state/sync-result.json').read_text())
            if delivered!=row:raise ValueError('CRIT queued ap3-sync output differs from fenced runtime result')
            save(deployment/'sync-queue'/(identity+'.json'),dict(command='ap3-sync',generation=identity,status='ok',result=row,output_sha256=digest(output.read_bytes())))
            (deployment/'sync-required.json').unlink()
            return row
        time.sleep(1)
    raise ValueError('CRIT queued ap3-sync timed out; pilot remains fenced: '+str(output))


def save(path,row):
    tmp=path.with_name('.'+path.name+'.tmp')
    with tmp.open('wb') as f:
        f.write(encoded(row));f.flush();os.fsync(f.fileno())
    os.replace(tmp,path)
    fd=os.open(path.parent,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('worktree',type=Path)
    p.add_argument('--prepare-bootstrap',action='store_true',help='review retained relocation plan; no changes unless --apply')
    p.add_argument('--apply',action='store_true',help='supervisor-only application of --prepare-bootstrap')
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--tools-root',type=Path,default=os.environ.get('PILOT_TEST_TOOLS_ROOT'))
    p.add_argument('--import-companions',type=Path,metavar='TARGET',help='export classified source for screening; target must not exist')
    p.add_argument('--adjudication',type=Path,help='supervisor screening adjudication (import only)')
    p.add_argument('--screen-candidates',type=Path,help='exact adjudicated location-only rows (import only)')
    p.add_argument('--deployment',type=Path,default=Path('/home/khalid/work/ap3-landed'))
    p.add_argument('--live',type=Path,default=Path('/home/khalid/work/baloot-autopilot3'))
    p.add_argument('--sync-queue',type=Path,default=Path('/home/khalid/work/codex-tasks/sknana-cmd'))
    p.add_argument('--supersede-sync',metavar='GENERATION',help='supervisor-only: replace this failed sync with a fully qualified newer landing; keep pilot fenced')
    p.add_argument('--retry-sync',action='store_true',help='requeue a failed landing sync; retain previous output in sync-queue')
    p.add_argument('--sync-timeout',type=float,default=240,help='seconds to await matching worker output and runtime receipt')
    p.add_argument('--bootstrap',action='store_true',help='first supervisor installation; requires clean live bytes and fenced service units')
    p.add_argument('--services-root',type=Path,default=Path('/home/khalid/.config/systemd/user'))
    p.add_argument('--cron-root',type=Path,default=Path('/etc'),help='cron inventory root; scans files named crontab and cron.* directories')
    p.add_argument('--user-crontab',type=Path,help='supervisor-exported complete user crontab (empty file if none)')
    p.add_argument('--companion-live-root',type=Path,default=Path('/home/khalid/work/codex-tasks'))
    p.add_argument('--evidence',type=Path)
    p.add_argument('--check-live',action='store_true')
    a=p.parse_args(argv)
    superseded_sync=None
    evidence=a.evidence or Path(tempfile.mkdtemp(prefix='pilot-landing-evidence-'))
    try:
        evidence.mkdir(parents=True,exist_ok=True)
        save(evidence/'landing-status.json',dict(status='running',phase='preflight'))
        if a.supersede_sync and (a.retry_sync or a.bootstrap or a.prepare_bootstrap or a.check_live):
            raise ValueError('--supersede-sync requires a normal newer landing')
        tree=a.worktree.resolve(strict=True)
        if a.import_companions:
            if not all((a.tools_root,a.adjudication,a.screen_candidates)):
                raise ValueError('import requires --tools-root, --adjudication and --screen-candidates')
            manifest=import_companions(a.tools_root,a.import_companions,a.adjudication,a.screen_candidates)
            save(evidence/'landing-status.json',dict(status='exported-for-screening',files=len(manifest['files']),source_generation=manifest['source_generation']))
            return 0
        base=git(tree,'rev-parse','refs/heads/tooling')
        if a.check_live:
            print('PASS landed generation '+str(verify_active(a.deployment,base,a.live)));return 0
        if a.apply and not a.prepare_bootstrap:raise ValueError('--apply requires --prepare-bootstrap')
        if a.prepare_bootstrap:
            if a.bootstrap or a.check_live:raise ValueError('--prepare-bootstrap is a separate migration operation')
            if a.apply and a.dry_run:raise ValueError('--apply and --dry-run are mutually exclusive')
            print(json.dumps(prepare_bootstrap(a.tools_root or a.companion_live_root,a.apply),sort_keys=True,indent=2))
            return 0
        if a.bootstrap:
            rows=bootstrap_prerequisites(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
            dirty=git(tree,'status','--porcelain','--untracked-files=all','--ignored')
            if dirty:rows.append(issue('candidate-dirty',tree,'candidate worktree is dirty; supervisor must commit intended range',
                                      'Review and commit the intended candidate changes after qualification; rerun bootstrap dry-run on that clean commit.'))
            if (a.deployment/'pending.json').exists():rows.append(issue('pending-transaction',a.deployment/'pending.json','interrupted landing transaction','Supervisor reconciles the reviewed journal before a fresh bootstrap; dry-run cannot change it.'))
            try:git(tree,'merge-base','--is-ancestor',base,git(tree,'rev-parse','HEAD'))
            except ValueError:rows.append(issue('candidate-history',tree,'candidate is not a fast-forward of tooling','Rebase the reviewed candidate on tooling and rerun both gates.'))
            try:checked_companion(tree)
            except (OSError,ValueError,KeyError) as error:
                rows.append(issue('qualification-tools',tree/'companion',str(error),'Supply the reviewed candidate companion tree and manifest.'))
            if rows:
                if a.evidence:
                    a.evidence.mkdir(parents=True,exist_ok=True)
                    save(a.evidence/'bootstrap-prerequisites.json',dict(schema=1,prerequisites=[dict({'class':r['class_']},**{k:v for k,v in r.items() if k!='class_'}) for r in rows]))
                raise Prerequisites(rows)
        # No ignored/untracked code may be tested but omitted from a commit.
        dirty=git(tree,'status','--porcelain','--untracked-files=all','--ignored')
        if dirty:raise ValueError('candidate worktree is dirty; supervisor must commit intended range: '+dirty[:1500])
        head=git(tree,'rev-parse','HEAD')
        if (a.deployment/'pending.json').exists():
            if a.dry_run:raise ValueError('interrupted landing transaction; dry-run cannot reconcile it')
            common=Path(git(tree,'rev-parse','--path-format=absolute','--git-common-dir'))
            recover_fd=os.open(common,os.O_RDONLY)
            try:
                fcntl.flock(recover_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                if recover_pending(a.deployment,tree,head,a.live):
                    if (a.deployment/'sync-required.json').exists():
                        row=json.loads((a.deployment/'sync-required.json').read_text())
                        wait_sync(a.deployment,row['generation'],a.sync_queue,a.sync_timeout)
                    print('RECOVERED verified landing '+head);return 0
            finally:os.close(recover_fd)
        if (a.deployment/'sync-required.json').exists():
            requirement=json.loads((a.deployment/'sync-required.json').read_text())
            if a.supersede_sync:
                if requirement['generation']!=a.supersede_sync or requirement['commit']!=base or head==base:
                    raise ValueError('supersede requires the exact outstanding generation and a newer candidate based on active tooling')
                active=verify_active(a.deployment,base,a.live,allow_sync=True)
                if active.name!=requirement['generation']:raise ValueError('outstanding sync differs from active generation')
                superseded_sync=requirement
            else:
                if a.dry_run:raise ValueError('CRIT outstanding landing sync; dry-run cannot reconcile it')
                if requirement['commit']!=head:raise ValueError('CRIT retry original landed commit or use supervisor --supersede-sync GENERATION')
                verify_active(a.deployment,head,a.live,allow_sync=True)
                identity=requirement['generation']
                if a.retry_sync:
                    output=a.sync_queue/('ap3-land-'+identity+'.out')
                    if output.exists():
                        retained=a.deployment/'sync-queue'/(identity+'-retry-'+str(time.time_ns())+'.out')
                        shutil.copy2(output,retained);output.unlink()
                    requirement['queued_at']=time.time();save(a.deployment/'sync-required.json',requirement)
                    queue_sync(a.sync_queue,identity)
                wait_sync(a.deployment,identity,a.sync_queue,a.sync_timeout)
                print('LANDED '+identity+'; ap3-sync verified');return 0
        elif a.supersede_sync:raise ValueError('no outstanding sync to supersede')
        git(tree,'merge-base','--is-ancestor',base,head)
        if a.tools_root is not None and a.tools_root.resolve()!=(tree/'companion').resolve():
            print('--tools-root is ignored for landing; candidate companion/ is required',file=sys.stderr)
        active=None
        if a.bootstrap:
            verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
            if companion_inventory(a.companion_live_root)!=checked_companion(tree)['files']:
                raise ValueError('bootstrap companion bytes differ from candidate manifest')
        else:
            active=verify_active(a.deployment,base,a.live,allow_sync=superseded_sync is not None)
        policy=expected_policy(tree,base)
        # An exclusive lock on the common git directory serializes landers. It
        # requires no lock-file write in dry-run and does not need the pilot.
        common=Path(git(tree,'rev-parse','--path-format=absolute','--git-common-dir'))
        fd=os.open(common,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with tempfile.TemporaryDirectory(prefix='pilot-generation-') as tmp:
                root=Path(tmp)
                copy_candidate(tree,tree/'companion',root)
                original=inventory(root)
                save(evidence/'landing-status.json',dict(status='running',phase='qualification',candidate=str(root/'baloot-autopilot3'),commit=head,policy=policy))
                receipt=qualify(root,evidence,policy,active)
                # Re-read candidate and companions: even an edit reverted before
                # testing ended cannot install bytes other than the frozen copy.
                with tempfile.TemporaryDirectory(prefix='pilot-recheck-') as again:
                    copy_candidate(tree,tree/'companion',Path(again))
                    if inventory(Path(again))!=original:raise ValueError('candidate or companions changed during qualification')
                if git(tree,'status','--porcelain','--untracked-files=all','--ignored'):raise ValueError('candidate became dirty during qualification')
                if git(tree,'rev-parse','HEAD')!=head or git(tree,'rev-parse','refs/heads/tooling')!=base:raise ValueError('candidate or tooling ref moved during qualification')
                if a.bootstrap:verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
                else:
                    if verify_active(a.deployment,base,a.live,allow_sync=superseded_sync is not None)!=active:
                        raise ValueError('active generation changed during qualification')
                if superseded_sync is not None and json.loads((a.deployment/'sync-required.json').read_text())!=superseded_sync:
                    raise ValueError('outstanding sync changed during qualification')
                if a.dry_run:
                    save(evidence/'dry-run.json',dict(receipt,commit=head,previous=base,activation=False))
                    print('ACCEPT dry-run: full selftest + E2E passed; complete generation '+receipt['manifest_sha256'])
                else:
                    names=(*ALIAS_DIRS,*(['heavy.sh'] if (root/'codex-tasks/heavy.sh').is_file() else []))
                    aliases={name:str(a.companion_live_root/name) for name in names} if a.bootstrap else None
                    identity=activate(root,receipt,a.deployment,tree,base,head,evidence,a.sync_queue,a.live if a.bootstrap else None,aliases,require_sync=True,superseded_sync=superseded_sync)
                    print('WAIT ap3-sync '+identity,flush=True)
                    wait_sync(a.deployment,identity,a.sync_queue,a.sync_timeout)
                    print('LANDED '+identity+'; ap3-sync verified')
        finally:os.close(fd)
        save(evidence/'landing-status.json',dict(json.loads((evidence/'landing-status.json').read_text()),status='accepted',phase='complete',dry_run=a.dry_run,commit=head))
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        prefix='CRIT landing sync unverified: ' if (a.deployment/'sync-required.json').exists() else 'REFUSE: '
        try:
            status=json.loads((evidence/'landing-status.json').read_text())
            save(evidence/'landing-status.json',dict(status,status='refused',reason=str(error)))
        except (OSError,ValueError):pass
        print(prefix+str(error)+'; evidence='+str(evidence),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
