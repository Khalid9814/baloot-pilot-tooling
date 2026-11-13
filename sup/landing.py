#!/usr/bin/env python3
"""Freeze, qualify, and atomically activate a dependency-complete generation.

Only the supervisor invokes activation. Dry-run never updates refs or live paths.
A crash between ref CAS and activation fails closed; re-running reconciles it.
"""
import argparse
import ast
import ctypes
import fcntl
import hashlib
import importlib.util
import json
import os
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
ENTRIES = ('baloot.sh','prep.sh','baloot-autoreview.sh','watchdog.sh','governor.py',
           'sup/ci-feedback.sh','sup/main-baseline.sh','sup/owner_telegram.py')
FENCED_UNITS = ('baloot-autopilot-main','baloot-autopilot-prep@','baloot-autoreview',
                'baloot-governor','baloot-watchdog','baloot-ci-feedback',
                'baloot-main-baseline','baloot-owner-telegram')
RUNTIME_FILES = ('sup/.ci-feedback-seen','baloot-log.txt','tracker.log','sup/p2defer.log',
                 '.baloot.lock','.gate.lock','.gate.lock.2','.prep-claim.lock',
                 '.prep-packet.lock','.prep-roadmap.lock','.watchdog.lock',
                 '.watchdog-selftest.lock','.main-baseline.lock',
                 '.baseline-capacity.lock','.tracker.lock')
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


def copy_candidate(tree, tools, dest):
    pilot = dest/'baloot-autopilot3'
    pilot.mkdir(parents=True)
    names = run(['git','-C',tree,'ls-files','--cached','--others','--exclude-standard','-z']).decode().split('\0')
    for name in filter(None,names):
        src = tree/name
        if src.is_symlink() or not src.is_file():
            raise ValueError('candidate member is not a regular file: '+name)
        out = pilot/name
        out.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,out)
    for name in ('baloot-state','baloot-runs'):
        (pilot/name).mkdir(exist_ok=True)
    for name in RUNTIME_FILES:
        (pilot/name).parent.mkdir(parents=True,exist_ok=True)
        (pilot/name).touch(exist_ok=True)
    (pilot/'rules/standing-lessons.md.lock').touch(exist_ok=True)
    for directory in COMPANION_DIRS:
        src = tools/directory
        if not src.is_dir():
            raise ValueError('missing companion directory: '+str(src))
        target = dest/'codex-tasks'/directory
        target.mkdir(parents=True)
        # Ship all source/data members, recursively, not just changed callers.
        for path in sorted(src.rglob('*')):
            rel = path.relative_to(src)
            if (any(part.startswith('.') or part in ('__pycache__','node_modules') for part in rel.parts) or
                path.suffix in ('.pyc','.log') or '.bak' in path.name or path.name.startswith('bak-')):
                continue
            if path.is_symlink():
                raise ValueError('companion symlink: '+str(path))
            if path.is_file() and not mutable_member(rel):
                out=target/rel;out.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,out)
    if (tools/'heavy.sh').is_file():shutil.copy2(tools/'heavy.sh',dest/'codex-tasks/heavy.sh')
    seal_candidate_identity(dest,git(tree,'rev-parse','HEAD'))
    return pilot


def seal_candidate_identity(root,commit):
    # Evidence producers must not rediscover an installed Git checkout while
    # running from a frozen artifact. Use the same identity as the wire packer,
    # including the read-only modes that activation will install.
    from code_generation import source_generation
    save(root/'generation.json',dict(schema=1,**source_generation(root,commit=commit,readonly=True)))


def check_companions(root):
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
    if result.returncode:raise ValueError('isolated companion import/API smoke failed: '+result.stderr[-2000:])


def expected_policy(tree, base):
    candidate=json.loads((tree/'sup/tests/e2e/expected-failures.json').read_text())
    raw=subprocess.run(['git','-C',str(tree),'show',base+':sup/tests/e2e/expected-failures.json'],capture_output=True)
    # Batch 0 bootstraps a fixed reviewed ceiling, never an arbitrary candidate.
    baseline=json.loads(raw.stdout) if raw.returncode==0 else BOOTSTRAP_EXPECTED
    if any(k not in baseline or baseline[k]!=v for k,v in candidate.items()):
        raise ValueError('EXPECTED_FAIL list grew or finding binding changed')
    return candidate


BOOTSTRAP_EXPECTED = {
    'legacy-queue-scope':'A6-01','queue-receipt':'A6-02',
    'slot-required-objects':'A5-01','writer-frozen-admission':'A6-03',
}


def qualify(root, evidence, policy):
    before=inventory(root)
    check_companions(root)
    env=dict(os.environ,PILOT_TREE=str(root/'baloot-autopilot3'),
             PILOT_TEST_TOOLS_ROOT=str(root/'codex-tasks'),PILOT_TEST_LOG_DIR=str(evidence/'private'))
    for key in ('GIT_DIR','GIT_WORK_TREE','PYTHONPATH','PYTHONHOME','PILOT_TEST_ROOT'):
        env.pop(key,None)
    checks=[]
    report_path=evidence/'private/e2e-report.json'
    for name,command,timeout in (
        ('selftest',['bash',str(root/'baloot-autopilot3/sup/selftest.sh')],3600),
        ('e2e',['bash',str(root/'baloot-autopilot3/sup/tests/e2e/run.sh'),str(root/'baloot-autopilot3')],600)):
        if name=='e2e':report_path.unlink(missing_ok=True)
        log=evidence/(name+'.log')
        with log.open('wb') as out:
            result=subprocess.run(command,stdout=out,stderr=subprocess.STDOUT,env=env,timeout=timeout)
        checks.append(dict(name=name,command=command,rc=result.returncode,log_sha256=digest(log.read_bytes())))
        if result.returncode:raise ValueError(f'{name} failed rc={result.returncode}; log={log}')
        if name=='e2e':
            if not report_path.is_file():raise ValueError('e2e did not produce a fresh report')
            checks[-1]['report_file_sha256']=digest(report_path.read_bytes())
            checks[-1]['report_sha256']=digest(encoded(json.loads(report_path.read_text())))
    report=json.loads(report_path.read_text())
    validate_report(report,policy)
    if inventory(root)!=before:raise ValueError('generation changed during qualification')
    return dict(schema=SCHEMA,manifest=before,manifest_sha256=digest(encoded(before)),checks=checks,e2e=report)


def validate_report(report,policy):
    rows=report['seams']
    if len(rows)!=len(E2E_SEAMS) or {row['name'] for row in rows}!=E2E_SEAMS:
        raise ValueError('E2E seam inventory missing, duplicated or changed')
    if not 0 <= report['seconds'] <= 600:raise ValueError('E2E exceeded runtime budget')
    for row in rows:
        if row['status']=='EXPECTED_FAIL' and policy.get(row['name'])!=row.get('finding'):
            raise ValueError('unauthorized EXPECTED_FAIL: '+row['name'])
        if row['status'] not in ('PASS','EXPECTED_FAIL'):raise ValueError('failed/missing E2E seam: '+row['name'])
        if not row.get('artifacts'):raise ValueError('E2E seam has no handoff evidence: '+row['name'])


def verify_active(deployment, tooling, live=None, allow_pending=False,check_aliases=True):
    if (deployment/'pending.json').exists() and not allow_pending:
        raise ValueError('interrupted landing transaction; supervisor must reconcile before execution')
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
    validate_report(receipt['e2e'],BOOTSTRAP_EXPECTED)
    if receipt['commit']!=tooling:raise ValueError('live generation != tooling HEAD')
    if inventory(generation)!=receipt['manifest']:raise ValueError('live tree has uncommitted or unverified changes')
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


def verify_companion_aliases(tools):
    # Never exchange conductor: its JSON/YAML/Markdown and adjacent process
    # custody remain mutable. Its registered daemon is refused by the unit scan.
    for name in ALIAS_DIRS:
        directory=tools/name
        if directory.is_symlink() or not directory.is_dir():
            raise ValueError('bootstrap companion must be a physical code directory: '+str(directory))
        for path in directory.rglob('*'):
            rel=path.relative_to(directory)
            if '__pycache__' in rel.parts:continue
            if mutable_member(rel):
                raise ValueError('mutable companion cannot become a readonly alias: '+str(path))
            if path.is_symlink():raise ValueError('bootstrap companion symlink: '+str(path))


def runtime_names(previous):
    return tuple(dict.fromkeys(('baloot-state','baloot-runs','autoreview',*RUNTIME_FILES,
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


def references_tree(text):
    return 'baloot-autopilot3' in text or 'codex-tasks' in text


def verify_references(services,cron_root,user_crontab):
    if not services.is_dir() or not cron_root.is_dir():raise ValueError('missing service/cron inventory directory')
    for unit in FENCED_UNITS:
        if not (services/(unit+'.service')).is_file():raise ValueError('missing fenced service: '+unit)
    for path in sorted(services.rglob('*')):
        if not path.is_file() or path.suffix not in ('.service','.conf'):continue
        lines=[line.strip() for line in path.read_text().splitlines()
               if line.strip() and not line.lstrip().startswith(('#',';'))]
        commands=[line.split('=',1)[1] for line in lines if line.startswith('Exec') and '=' in line]
        required=path.name.removesuffix('.service') in FENCED_UNITS
        if path.suffix=='.conf' and any(line.startswith('Exec') for line in lines):
            # Drop-ins can replace inherited commands, including with relative
            # paths. Require folding them into the reviewed base unit instead.
            raise ValueError('service Exec override must be reviewed: '+str(path))
        if required or any(references_tree(line) for line in lines):
            if not commands or not all(fenced_command(command) for command in commands):
                raise ValueError('unfenced service reference: '+str(path))
    if user_crontab is None:
        result=subprocess.run(['crontab','-l'],capture_output=True,text=True)
        if result.returncode and 'no crontab for' not in result.stderr.lower():
            raise ValueError('cannot inventory user crontab; supply supervisor-exported --user-crontab')
        cron=[('user crontab',result.stdout)]
    else:cron=[(str(user_crontab),user_crontab.read_text())]
    paths=([cron_root/'crontab'] + [p for d in cron_root.glob('cron.*') for p in d.rglob('*')])
    cron += [(str(path),path.read_text()) for path in sorted(paths) if path.is_file()]
    for name,text in cron:
        for line in text.splitlines():
            if not line.lstrip().startswith('#') and references_tree(line):
                # Cron has no namespace/runtime fence; migrate to reviewed units.
                raise ValueError('unfenced cron reference: '+name)


def verify_bootstrap(tree,live,base,deployment,services,companions,cron_root,user_crontab=None):
    if live.is_symlink() or not live.is_dir() or (deployment/'current').exists():
        raise ValueError('bootstrap requires the original live directory and no current generation')
    verify_runtime_device(live,deployment)
    verify_companion_aliases(companions)
    verify_references(services,cron_root,user_crontab)
    common=git(tree,'rev-parse','--path-format=absolute','--git-common-dir')
    prefix=['git','--git-dir='+common,'--work-tree='+str(live)]
    try:run(prefix+['diff','--quiet',base,'--'])
    except ValueError as error:raise ValueError('live tree has uncommitted tracked changes from tooling HEAD') from error
    extras=run(prefix+['ls-files','--others','--exclude-standard']).decode().strip()
    if extras:raise ValueError('live tree has uncommitted/untracked changes: '+extras[:1000])
    if (deployment/'bootstrap-previous').exists():raise ValueError('bootstrap backup already exists')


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


def activate(root, receipt, deployment, tree, base, head, evidence=None, sync_queue=None,bootstrap_live=None,companion_aliases=None):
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
    save(deployment/'pending.json',dict(previous=base,commit=head,generation=identity,sync_queue=str(sync_queue),bootstrap_live=str(bootstrap_live) if bootstrap_live else None,companion_aliases=companion_aliases or {}))
    # Sync intent is durable before activation, so a crash cannot lose it.
    (deployment/'sync-queue').mkdir(exist_ok=True)
    save(deployment/'sync-queue'/(identity+'.json'),dict(command='ap3-sync',generation=identity,commit=head))
    git(tree,'update-ref','refs/heads/tooling',head,base)
    temporary=deployment/('.current-'+str(os.getpid()))
    temporary.symlink_to(Path('generations')/identity)
    os.replace(temporary,deployment/'current')
    if bootstrap_live:finish_bootstrap(deployment,bootstrap_live,companion_aliases)
    verify_active(deployment,head,allow_pending=True)
    queue_sync(sync_queue,identity)
    (deployment/'pending.json').unlink()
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
        verify_active(deployment,current,live,allow_pending=True)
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
    verify_active(deployment,head,live,allow_pending=True)
    queue_sync(Path(row['sync_queue']),row['generation'])
    path.unlink();return True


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
    p.add_argument('--dry-run',action='store_true')
    p.add_argument('--tools-root',type=Path,default=os.environ.get('PILOT_TEST_TOOLS_ROOT'))
    p.add_argument('--deployment',type=Path,default=Path('/home/khalid/work/ap3-landed'))
    p.add_argument('--live',type=Path,default=Path('/home/khalid/work/baloot-autopilot3'))
    p.add_argument('--sync-queue',type=Path,default=Path('/home/khalid/work/codex-tasks/sknana-cmd'))
    p.add_argument('--bootstrap',action='store_true',help='first supervisor installation; requires clean live bytes and fenced service units')
    p.add_argument('--services-root',type=Path,default=Path('/home/khalid/.config/systemd/user'))
    p.add_argument('--cron-root',type=Path,default=Path('/etc'),help='cron inventory root; scans files named crontab and cron.* directories')
    p.add_argument('--user-crontab',type=Path,help='supervisor-exported complete user crontab (empty file if none)')
    p.add_argument('--companion-live-root',type=Path,default=Path('/home/khalid/work/codex-tasks'))
    p.add_argument('--evidence',type=Path)
    p.add_argument('--check-live',action='store_true')
    a=p.parse_args(argv)
    try:
        tree=a.worktree.resolve(strict=True)
        base=git(tree,'rev-parse','refs/heads/tooling')
        if a.check_live:
            print('PASS landed generation '+str(verify_active(a.deployment,base,a.live)));return 0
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
                    print('RECOVERED verified landing '+head);return 0
            finally:os.close(recover_fd)
        git(tree,'merge-base','--is-ancestor',base,head)
        if a.bootstrap:verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
        else:verify_active(a.deployment,base,a.live)
        if a.tools_root is None:raise ValueError('--tools-root is required for a complete companion generation')
        tools=a.tools_root.resolve(strict=True)
        policy=expected_policy(tree,base)
        evidence=a.evidence or Path(tempfile.mkdtemp(prefix='pilot-landing-evidence-'))
        evidence.mkdir(parents=True,exist_ok=True)
        # An exclusive lock on the common git directory serializes landers. It
        # requires no lock-file write in dry-run and does not need the pilot.
        common=Path(git(tree,'rev-parse','--path-format=absolute','--git-common-dir'))
        fd=os.open(common,os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with tempfile.TemporaryDirectory(prefix='pilot-generation-') as tmp:
                root=Path(tmp)
                copy_candidate(tree,tools,root)
                original=inventory(root)
                receipt=qualify(root,evidence,policy)
                # Re-read candidate and companions: even an edit reverted before
                # testing ended cannot install bytes other than the frozen copy.
                with tempfile.TemporaryDirectory(prefix='pilot-recheck-') as again:
                    copy_candidate(tree,tools,Path(again))
                    if inventory(Path(again))!=original:raise ValueError('candidate or companions changed during qualification')
                if git(tree,'status','--porcelain','--untracked-files=all','--ignored'):raise ValueError('candidate became dirty during qualification')
                if git(tree,'rev-parse','HEAD')!=head or git(tree,'rev-parse','refs/heads/tooling')!=base:raise ValueError('candidate or tooling ref moved during qualification')
                if a.bootstrap:verify_bootstrap(tree,a.live,base,a.deployment,a.services_root,a.companion_live_root,a.cron_root,a.user_crontab)
                else:verify_active(a.deployment,base,a.live)
                if a.dry_run:
                    save(evidence/'dry-run.json',dict(receipt,commit=head,previous=base,activation=False))
                    print('ACCEPT dry-run: full selftest + E2E passed; complete generation '+receipt['manifest_sha256'])
                else:
                    names=(*ALIAS_DIRS,*(['heavy.sh'] if (root/'codex-tasks/heavy.sh').is_file() else []))
                    aliases={name:str(a.companion_live_root/name) for name in names} if a.bootstrap else None
                    print('LANDED '+activate(root,receipt,a.deployment,tree,base,head,evidence,a.sync_queue,a.live if a.bootstrap else None,aliases))
        finally:os.close(fd)
        return 0
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:
        print('REFUSE: '+str(error),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
