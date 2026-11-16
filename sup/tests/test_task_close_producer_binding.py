"""Hosted local-kernel controller/source observations; not deployment or GO proof.

Private copies contain the ACTUAL full sup source plus root producer entries and
require the composed source-profile v2. Tests use real processes, directory FDs,
shared/exclusive flock state and /proc. No production fixture flag is installed.
"""
import ast
import errno
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import psutil

SOURCE = Path(__file__).resolve().parents[2]
_OBSERVE = '''import json,sys
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1]+'/sup')
from task_close import producer_binding
try:print(json.dumps(dict(ok=True,value=producer_binding.capture(json.loads(sys.argv[2])))))
except producer_binding.Held as error:print(json.dumps(dict(ok=False,error=str(error))))
'''
_ACTOR = '''import fcntl,json,os,sys
from pathlib import Path
import psutil
fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY)
fcntl.flock(fd,fcntl.LOCK_SH)
print(json.dumps(dict(fd=fd,identity=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time()))),flush=True)
sys.stdin.read()
'''
_SELF = '''import fcntl,json,os,sys
from pathlib import Path
import psutil
sys.dont_write_bytecode=True
sys.path.insert(0,sys.argv[1]+'/sup')
from task_close import producer_binding,source_profile
fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY)
fcntl.flock(fd,fcntl.LOCK_SH);os.environ['TASK_PRODUCER_SOURCE_FD']=str(fd)
actor=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
mode=sys.argv[2]
original=source_profile.capture
if mode!='good':
 def changed():
  profile=original() # REAL full-source verifier, never fabricated proof
  if mode=='unlock':fcntl.flock(fd,fcntl.LOCK_UN)
  elif mode=='replace':
   replacement=os.open(sys.argv[3],os.O_RDONLY|os.O_DIRECTORY)
   fcntl.flock(replacement,fcntl.LOCK_SH);os.dup2(replacement,fd);os.close(replacement)
  else:raise AssertionError(mode)
  return profile
 source_profile.capture=changed # negative-only deterministic actual-FD race
try:print(json.dumps(dict(ok=True,value=producer_binding.capture(actor))))
except producer_binding.Held as error:print(json.dumps(dict(ok=False,error=str(error))))
'''


class ProducerBindingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.pilot = self.base / 'source/baloot-autopilot3'
        self.pilot.mkdir(parents=True)
        shutil.copytree(SOURCE / 'sup', self.pilot / 'sup',
                        ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for name in ('prep.sh', 'baloot-autoreview-cloud.sh'):
            shutil.copy2(SOURCE / name, self.pilot / name)
        self.actor = dict(pid=os.getpid(),
            boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            created=psutil.Process().create_time())
        self.fd = os.open(self.pilot, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        fcntl.flock(self.fd, fcntl.LOCK_SH)

    def observe(self, *, actor=None, number=None, pilot=None, environment=None):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1',
                   TASK_PRODUCER_SOURCE_FD=str(self.fd if number is None else number))
        if environment:
            env.update(environment)
        process = subprocess.run([sys.executable, '-B', '-c', _OBSERVE,
            str(pilot or self.pilot), json.dumps(self.actor if actor is None else actor)],
            env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=45, check=True)
        return json.loads(process.stdout)

    def self_observe(self, mode):
        foreign = self.base / 'old-source'
        foreign.mkdir()
        process = subprocess.run([sys.executable, '-B', '-c', _SELF,
            str(self.pilot), mode, str(foreign)],
            text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            timeout=45, check=True)
        return json.loads(process.stdout)

    def test_real_ancestor_directory_shared_lease_binds_actual_source(self):
        actual = self.observe()
        self.assertTrue(actual['ok'], actual)
        value = actual['value']
        self.assertEqual(value['schema'], 'task-local-producer-binding/v1')
        self.assertEqual(value['scope'], 'local-only')
        self.assertEqual(value['actor'], dict(self.actor, uid=os.getuid()))
        self.assertEqual(value['source_fd'], self.fd)
        st = self.pilot.stat()
        self.assertEqual(value['source_directory'], dict(device=st.st_dev, inode=st.st_ino))
        self.assertEqual(value['source_profile_schema'], 'task-source-profile/v2')
        self.assertRegex(value['source_profile_digest'], r'^[0-9a-f]{64}$')
        self.assertNotIn(str(self.pilot), json.dumps(value))

    def test_self_actor_with_real_source_descriptor_is_supported(self):
        actual = self.self_observe('good')
        self.assertTrue(actual['ok'], actual)
        self.assertEqual(actual['value']['scope'], 'local-only')

    def test_capture_does_not_upgrade_unlock_or_close_actor_descriptor(self):
        self.assertTrue(self.observe()['ok'])
        self.assertEqual(os.fstat(self.fd).st_ino, self.pilot.stat().st_ino)
        probe = os.open(self.pilot, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with self.assertRaises(OSError) as raised:
                fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn(raised.exception.errno, (errno.EAGAIN, errno.EWOULDBLOCK))
        finally:
            os.close(probe)

    def test_missing_locator_is_held(self):
        self.assertFalse(self.observe(environment={'TASK_PRODUCER_SOURCE_FD': ''})['ok'])

    def test_invalid_descriptor_locator_is_held(self):
        for value in ('-1', '0', '2', 'root', '/proc/self/fd/10', '1;true', '9' * 20):
            with self.subTest(value=value):
                self.assertFalse(self.observe(environment={'TASK_PRODUCER_SOURCE_FD': value})['ok'])

    def test_unavailable_actor_descriptor_is_held(self):
        number = os.open(self.pilot, os.O_RDONLY | os.O_DIRECTORY)
        os.close(number)
        self.assertFalse(self.observe(number=number)['ok'])

    def test_regular_file_descriptor_is_held(self):
        number = os.open(self.pilot / 'prep.sh', os.O_RDONLY)
        try:
            fcntl.flock(number, fcntl.LOCK_SH)
            self.assertFalse(self.observe(number=number)['ok'])
        finally:
            os.close(number)

    def test_unlocked_same_directory_cannot_borrow_another_descriptor_lock(self):
        number = os.open(self.pilot, os.O_RDONLY | os.O_DIRECTORY)
        try:
            # self.fd really holds SH on this inode; locator number has no lock.
            self.assertFalse(self.observe(number=number)['ok'])
        finally:
            os.close(number)

    def test_exclusive_lock_is_not_the_required_shared_source_lease(self):
        fcntl.flock(self.fd, fcntl.LOCK_EX)
        self.assertFalse(self.observe()['ok'])

    def test_foreign_source_directory_shared_lock_is_held(self):
        foreign = self.base / 'foreign'
        foreign.mkdir()
        number = os.open(foreign, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(number, fcntl.LOCK_SH)
            self.assertFalse(self.observe(number=number)['ok'])
        finally:
            os.close(number)

    def test_old_controller_same_bytes_new_cli_directory_still_held(self):
        current = self.base / 'new-source/baloot-autopilot3'
        shutil.copytree(self.pilot, current)
        # Same complete source bytes do not establish a held lease on NEW root.
        self.assertFalse(self.observe(pilot=current)['ok'])

    def test_snapshot_directory_descriptor_is_not_installed_source_root(self):
        snapshot = self.base / 'baloot-snap-private'
        snapshot.mkdir()
        (snapshot / 'prep.sh').write_bytes((self.pilot / 'prep.sh').read_bytes())
        number = os.open(snapshot, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(number, fcntl.LOCK_SH)
            self.assertFalse(self.observe(number=number)['ok'])
        finally:
            os.close(number)

    def test_wrong_boot_and_process_start_are_held(self):
        self.assertFalse(self.observe(actor=dict(self.actor, boot='wrong-boot'))['ok'])
        self.assertFalse(self.observe(actor=dict(self.actor, created=self.actor['created'] + 1))['ok'])

    def test_nonancestor_actual_process_cannot_supply_source_lease(self):
        process = subprocess.Popen([sys.executable, '-B', '-c', _ACTOR, str(self.pilot)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            actual = json.loads(process.stdout.readline())
            self.assertFalse(self.observe(actor=actual['identity'], number=actual['fd'])['ok'])
        finally:
            process.stdin.close()
            process.wait(timeout=10)
            process.stdout.close()
            process.stderr.close()

    def test_unknown_or_malformed_actor_identity_is_held(self):
        for actor in ({}, dict(self.actor, pid=True), dict(self.actor, pid=0),
                      dict(self.actor, created='now'), dict(self.actor, created=float('inf'))):
            with self.subTest(actor=actor):
                self.assertFalse(self.observe(actor=actor)['ok'])

    def test_source_changed_after_retained_task_profile_changes_local_digest(self):
        before = self.observe()
        self.assertTrue(before['ok'], before)
        with (self.pilot / 'sup/resource_lifetime.py').open('ab') as stream:
            stream.write(b'\n# changed actual controller helper\n')
        after = self.observe()
        self.assertTrue(after['ok'], after)
        self.assertNotEqual(before['value']['source_profile_digest'],
                            after['value']['source_profile_digest'])

    def test_actual_source_lease_release_during_capture_is_held(self):
        self.assertFalse(self.self_observe('unlock')['ok'])

    def test_actual_source_descriptor_replacement_during_capture_is_held(self):
        self.assertFalse(self.self_observe('replace')['ok'])

    def test_host_and_profile_environment_are_not_authority(self):
        before = self.observe()
        self.assertTrue(before['ok'], before)
        after = self.observe(environment={'BALOOT_HOST': 'remote-untrusted',
            'TASK_PRODUCER_SOURCE_ROOT': '/forged', 'TASK_PRODUCER_SOURCE_PROFILE': '{}',
            'TASK_PRODUCER_SOURCE_GENERATION': '0' * 64})
        self.assertTrue(after['ok'], after)
        self.assertEqual(after['value'], before['value'])

    def test_only_actor_is_public_api_input_and_no_remote_pid_interface_exists(self):
        tree = ast.parse((self.pilot / 'sup/task_close/producer_binding.py').read_text())
        capture = next(node for node in tree.body
                       if isinstance(node, ast.FunctionDef) and node.name == 'capture')
        self.assertEqual([arg.arg for arg in capture.args.args], ['actor'])
        self.assertIsNone(capture.args.kwarg)
        self.assertEqual(capture.args.kwonlyargs, [])


if __name__ == '__main__':
    unittest.main()
