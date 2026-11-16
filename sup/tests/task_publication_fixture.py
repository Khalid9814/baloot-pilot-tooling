"""Actual full-source CLI fixture with a declared harmless external effect.

Only the external command is a stand-in: it checks its own pre-GO custody and
writes private markers. No Task/PR fence, reserve, claim or drain is mocked.
"""
from contextlib import ExitStack,contextmanager
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time

SUP = Path(__file__).resolve().parents[1]
PROBE = r'''import json,os,sys,time
from pathlib import Path
import psutil
state,marker,release,mode=map(str,sys.argv[1:])
pid=os.getpid();boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
created=psutil.Process(pid).create_time();group=os.getpgrp()
hits=[]
for path in (Path(state)/'task-publications').glob('*/*.json'):
 row=json.loads(path.read_bytes())
 if row['identity']['pid']==pid:hits.append(row)
assert len(hits)==1, 'actual child must be durably registered before any effect'
row=hits[0]
assert row['phase']=='registered'
assert row['identity']['boot']==boot and row['identity']['created']==created
assert row['group']==group==pid
go=json.loads((Path(state)/'.task-close/task-effect-go'/ (row['id']+'.json')).read_bytes())
assert go['publication_id']==row['id'] and go['kind']==row['kind']
assert go['run_custody_id']==row['run_custody']['id']
assert go['publisheridentity']==row['run_custody']['publisheridentity']
assert go['publisheridentity']==dict(pid=pid,boot=boot,created=created)
assert go['source_profile_sha256']==row['source_profile_sha256']
assert 'TASK_PRODUCER_SOURCE_FD' not in os.environ
assert str(row['run_custody']['resourcefd']) in os.environ['PILOT_RESOURCE_FDS'].split(',')
if mode=='nested':
 from task_close import publishers
 enclosing=publishers.enclosing_go(state,None,7,row['claim'])
 assert enclosing['id']==row['id'], 'nested trusted publisher must reuse its exact enclosing GO'
Path(marker).write_text(json.dumps(dict(pid=pid,boot=boot,created=created,group=group,record=row,
                                       source_locator_present='TASK_PRODUCER_SOURCE_FD' in os.environ)))
def wait():
 deadline=time.monotonic()+20
 while not Path(release).exists():
  if time.monotonic()>deadline:raise SystemExit(3)
  time.sleep(.02)
if mode=='wait':wait()
elif mode in ('fork','detach'):
 child=os.fork()
 if child==0:
  if mode=='detach':os.setsid()
  Path(marker+'.descendant').write_text(json.dumps(dict(pid=os.getpid(),group=os.getpgrp())))
  for fd in (0,1,2):
   try:os.close(fd)
   except OSError:pass
  wait();os._exit(0)
 os._exit(0)
'''


class PublicationFixture:
    def __init__(self, test):
        self.test = test
        self.processes = []
        self.stack = ExitStack()
        self.source_fd = None
        self.temp = tempfile.TemporaryDirectory()
        test.addCleanup(self.cleanup)
        self.tree = Path(self.temp.name) / 'pilot'
        self.tree.mkdir()
        self.sup = self.tree / 'sup'
        shutil.copytree(SUP, self.sup, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name in ('prep.sh','baloot-autoreview-cloud.sh'):
            shutil.copy2(SUP.parent/name,self.tree/name)
        self.state = self.tree / 'baloot-state'
        self.state.mkdir()
        self.work = self.tree / 'baloot-runs/prep1.effect'
        (self.work/'repo').mkdir(parents=True)
        from sup.tests.task_close_fixture import owned_run
        self.stack.enter_context(owned_run(self.work))
        from resource_lifetime import inherited_fds
        self.resource_fds=inherited_fds()
        self.source_fd=os.open(self.tree,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        fcntl.flock(self.source_fd,fcntl.LOCK_SH)
        self.probe = self.work / 'harmless-effect.py'
        self.probe.write_text(PROBE)
        # Effects are runtime, not edits to the complete attested source tree.
        self.marker = self.work / 'effect.json'
        self.release = self.work / 'release-effect'
        self.env = dict(os.environ, BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks',
                        BALOOT2_SHADOW='0', PYTHONDONTWRITEBYTECODE='1',
                        TASK_PRODUCER_SOURCE_FD=str(self.source_fd),
                        PILOT_RESOURCE_FDS=','.join(map(str,self.resource_fds)),
                        PYTHONPATH=str(self.sup) + os.pathsep + str(self.tree))
        for name in ('AP3_LANDED_GENERATION', 'AP3_DEPLOYMENT', 'TASK_CUSTODY_CONTEXT'):
            self.env.pop(name, None)
        self.packet = 'TASK_CODE: PUB\n'
        reserved = self.custody('reserve', 'khalidWorks', str(os.getpid()), text=self.packet)
        test.assertEqual(reserved.returncode, 0, reserved.stderr)
        self.task = json.loads(reserved.stdout)
        self.context = self.holder(self.task)
        self.env['TASK_CUSTODY_CONTEXT'] = json.dumps(self.context)
        bound_run=self.update(dict(run=str(self.work)))
        test.assertEqual(bound_run.returncode,0,bound_run.stderr)
        self.claim_generation = None

    @staticmethod
    def holder(task):
        return dict(task_code=task['task_code'], generation=task['generation'], host=task['host'],
                    identity={k: task['identity'][k] for k in ('pid', 'boot', 'created')})

    def custody(self, op, *args, text=None, env=None):
        if op in ('reserve','update'):op+='-task-v1'
        return subprocess.run([sys.executable, str(self.sup / 'task_custody.py'), op, str(self.state), *args],
                              input=text, env=env or self.env, capture_output=True, text=True, timeout=10,
                              pass_fds=self.resource_fds)

    def update(self, fields, *, generation=None, env=None):
        result = self.custody('update', self.task['task_code'], generation or self.task['generation'],
                              json.dumps(fields), env=env)
        if result.returncode == 0:
            self.task = json.loads(result.stdout)
        return result

    def bind(self):
        result = self.update(dict(pr=7, phase='bound'))
        self.test.assertEqual(result.returncode, 0, result.stderr)
        claimed = subprocess.run(['bash', str(self.sup / 'claim.sh'), 'claim-task-repair-v2', '7',
                                  'khalidWorks', str(os.getpid())], env=self.env,
                                 capture_output=True, text=True, timeout=10)
        self.test.assertEqual(claimed.returncode, 0, claimed.stderr)
        self.claim_generation = claimed.stdout.strip()

    def argv(self, *, bound=False, mode='probe', context=None, pid=None, kind='publish'):
        result = [sys.executable, str(self.sup / 'task-publish.py'), '--state', str(self.state),
                  '--context', json.dumps(self.context if context is None else context), '--kind', kind,
                  '--host', 'khalidWorks', '--pid', str(os.getpid() if pid is None else pid)]
        if bound:
            result += ['--pr', '7', '--generation', self.claim_generation]
        return [*result, '--', sys.executable, str(self.probe), str(self.state),
                str(self.marker), str(self.release), mode]

    def launch(self, **kwargs):
        process = subprocess.Popen(self.argv(**kwargs), env=self.env, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, text=True,cwd=self.work/'repo',pass_fds=self.resource_fds)
        self.processes.append(process)
        return process

    def run(self, **kwargs):
        return subprocess.run(self.argv(**kwargs), env=self.env, capture_output=True, text=True, timeout=10,
                              cwd=self.work/'repo',pass_fds=self.resource_fds)

    def run_code(self, code, *args):
        return subprocess.run([sys.executable, '-c', code, str(self.state), *map(str, args)], env=self.env,
                              capture_output=True, text=True, timeout=10)

    def rows(self):
        return [json.loads(path.read_bytes()) for path in
                sorted((self.state / 'task-publications' / self.task['generation']).glob('*.json'))]

    def task_path(self):
        return self.state / 'task-leases' / (self.task['task_code'] + '.json')

    @contextmanager
    def mutex(self):
        with (self.state / '.claimlock.mutex').open('a') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            yield

    def closing_negative_fixture(self):
        # A refusal-only precondition, never a fabricated successful close proof.
        row = json.loads(self.task_path().read_bytes())
        row['phase'] = 'closing'
        self.task_path().write_text(json.dumps(row))

    def drain(self):
        return self.run_code('''import json,sys
from task_close import records,publishers
state=sys.argv[1]
with records.locked(state):
 row=records.task(state,'PUB')
 print(json.dumps(publishers.drain(state,row,7)))
''')

    def wait(self, predicate, description, seconds=5):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.02)
        self.test.fail('timed out waiting for ' + description)

    def effect(self):
        return self.wait(lambda: json.loads(self.marker.read_bytes()) if self.marker.exists() else None,
                         'actual harmless effect after GO')

    def cleanup(self):
        release=getattr(self,'release',None)
        if release is not None and release.parent.is_dir():release.touch()
        for process in self.processes:
            if process.poll() is None:
                process.kill()
            try:
                process.communicate(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=3)
        # Kill only sessions created and durably registered by our actual CLI.
        for row in self.rows() if hasattr(self,'task') else []:
            group = row.get('group')
            if type(group) is int and group > 0 and group == row['identity']['pid'] and group != os.getpgrp():
                try:
                    os.killpg(group, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        self.stack.close()
        if self.source_fd is not None:
            os.close(self.source_fd);self.source_fd=None
        self.temp.cleanup()
