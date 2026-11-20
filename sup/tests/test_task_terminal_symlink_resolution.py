import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import task_terminal

RAW = b'TASK_CODE: T\nEXPECTED_FILES: x.py\n'


class TerminalResolution(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root/'state'
        (self.state/'task-terminal').mkdir(parents=True)

    def record(self, **extra):
        row = dict(task_code='T', holds={}, admitted=[])
        row.update(extra)
        path = self.state/'task-terminal/T.json'
        path.write_text(json.dumps(row, sort_keys=True))
        return path

    def run_cli(self, *args, timeout=5, env=None, input=None):
        child_env = os.environ.copy()
        child_env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        if env:
            child_env.update(env)
        return subprocess.run([sys.executable, '-B', *map(str, args)],
                              capture_output=True, text=True, timeout=timeout,
                              env=child_env, input=input)

    def terminal_cli(self, *args, **kwargs):
        return self.run_cli(SUP/'task_terminal.py', *args, **kwargs)

    def custody_cli(self, *args, input=None, **kwargs):
        return self.run_cli(SUP/'task_custody.py', *args, input=input, **kwargs)

    def reserve_cli(self):
        result = self.custody_cli('reserve', self.state, 'khalidWorks', os.getpid(),
                                  input=RAW.decode())
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)

    def held_lease_cli(self):
        lease = self.reserve_cli()
        result = self.custody_cli('update', self.state, 'T', lease['generation'],
                                  json.dumps(dict(phase='terminal-held',
                                                  incident='captured incident')))
        self.assertEqual(result.returncode, 0, result.stderr)
        return lease

    def test_symlink_release_and_dangling_symlink_refuse(self):
        packet = self.root/'packet'
        packet.write_bytes(RAW)
        target = self.root/'outside.json'
        original = json.dumps(dict(task_code='T', holds={}, admitted=[]))
        target.write_text(original)
        (self.state/'task-terminal/T.json').symlink_to(target)
        result = self.terminal_cli(self.state, packet)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(target.read_text(), original)
        (self.state/'task-terminal/T.json').unlink()
        (self.state/'task-terminal/T.json').symlink_to(self.root/'missing')
        result = self.terminal_cli(self.state, packet)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('terminal task hold unreadable', result.stderr)

    def test_fifo_loader_rejects_nonregular_record_with_held_descriptor(self):
        path = self.state/'task-terminal/T.json'
        os.mkfifo(path)
        fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(fd, json.dumps(dict(task_code='T', holds={}, admitted=[])).encode())
            with self.assertRaisesRegex(ValueError, '^regular terminal record required$'):
                task_terminal._load(path)
        finally:
            os.close(fd)

    def test_fifo_cli_refuses_without_blocking(self):
        path = self.state/'task-terminal/T.json'
        os.mkfifo(path)
        reader = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        writer = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
        try:
            os.write(writer, json.dumps(dict(task_code='T', holds={}, admitted=[])).encode())
            packet = self.root/'packet'
            packet.write_bytes(RAW)
            result = self.terminal_cli(self.state, packet, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('terminal task hold unreadable', result.stderr)
        finally:
            os.close(writer)
            os.close(reader)

    def test_update_cli_holds_packet_and_refuses_symlink_target(self):
        lease = self.reserve_cli()
        result = self.custody_cli('update', self.state, 'T', lease['generation'],
                                  json.dumps(dict(phase='terminal-held',
                                                  incident='captured incident')))
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads((self.state/'task-terminal/T.json').read_text())
        self.assertIn(task_terminal.digest(RAW), row['holds'])

        # A fresh lease exercises hold() against a valid symlink target.
        second = self.state/'second'
        second.mkdir()
        lease2 = self.custody_cli('reserve', second, 'khalidWorks', os.getpid(),
                                  input=RAW.decode())
        self.assertEqual(lease2.returncode, 0, lease2.stderr)
        outside = self.root/'outside.json'
        original = json.dumps(dict(task_code='T', holds={}, admitted=[]), sort_keys=True)
        outside.write_text(original)
        terminal_dir = second/'task-terminal'
        terminal_dir.mkdir()
        (terminal_dir/'T.json').symlink_to(outside)
        denied = self.custody_cli('update', second, 'T',
                                  json.loads(lease2.stdout)['generation'],
                                  json.dumps(dict(phase='terminal-held', incident='x')))
        self.assertNotEqual(denied.returncode, 0)
        self.assertEqual(outside.read_text(), original)

    def test_reserve_cli_applies_problem_and_denies_dangling_problem_symlink(self):
        self.held_lease_cli()
        row = json.loads((self.state/'task-terminal/T.json').read_text())
        row['holds'][task_terminal.digest(RAW)] = dict(reason='incident', incident='retained')
        (self.state/'task-terminal/T.json').write_text(json.dumps(row))
        denied = self.custody_cli('reserve', self.state, 'khalidWorks', os.getpid(),
                                  input=RAW.decode())
        self.assertNotEqual(denied.returncode, 0)

        terminal = self.state/'task-terminal/T.json'
        terminal.unlink()
        terminal.symlink_to(self.root/'absent-terminal-record')
        dangling = self.custody_cli('reserve', self.state, 'khalidWorks', os.getpid(),
                                    input=RAW.decode())
        self.assertNotEqual(dangling.returncode, 0)
        self.assertIn('task already has custody', dangling.stderr)

    def owner_env(self):
        from sup.tests import owner_fixture

        row = json.loads((self.state/'task-terminal/T.json').read_text())
        incident = row['holds'][task_terminal.digest(RAW)]
        _, subject, question = task_terminal.resolution_authority(self.state, RAW, incident)
        extra = ('- 2026-11-12T00:00:00Z OWNER chat '+subject+
                 ' Question: «'+question+'» Answer verbatim: «yes»\n')
        env = owner_fixture.write(self.root, extra)
        env['BALOOT_OWNER_LEDGER'] = env['LEDGER']
        return env

    def test_resolve_cli_refuses_symlink(self):
        path = self.record(holds={task_terminal.digest(RAW):
                                  dict(reason='incident', incident='retained')})
        target = self.root/'valid-copy.json'
        target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)
        packet = self.root/'packet'
        packet.write_bytes(RAW)
        env = self.owner_env()
        result = self.terminal_cli('resolve', self.state, packet,
                                   'ledger:2026-11-12T00:00:00Z', env=env)
        self.assertNotEqual(result.returncode, 0)

    def test_resolve_cli_rechecks_inode_after_waiting_for_claim_lock(self):
        path = self.record(holds={task_terminal.digest(RAW):
                                  dict(reason='incident', incident='retained')})
        packet = self.root/'packet'
        packet.write_bytes(RAW)
        env = self.owner_env()
        lockpath = self.state/'.claimlock.mutex'
        fd = os.open(lockpath, os.O_CREAT | os.O_RDWR, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        child_env = os.environ.copy()
        child_env.update(BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0', **env)
        child = subprocess.Popen(
            [sys.executable, '-B', str(SUP/'task_terminal.py'), 'resolve',
             str(self.state), str(packet), 'ledger:2026-11-12T00:00:00Z'],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=child_env)
        deadline = time.monotonic()+5
        try:
            proc_fds = Path('/proc')/str(child.pid)/'fd'
            while time.monotonic() < deadline:
                try:
                    if any(os.readlink(proc_fds/name) == str(lockpath)
                           for name in os.listdir(proc_fds)):
                        break
                except (FileNotFoundError, PermissionError):
                    pass
                time.sleep(.01)
            else:
                self.fail('resolve child did not open claim lock before deadline')
            old_inode = path.stat().st_ino
            replacement = path.with_suffix('.replacement')
            replacement.write_bytes(path.read_bytes())
            os.replace(replacement, path)
            self.assertNotEqual(old_inode, path.stat().st_ino)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
        _, stderr = child.communicate(timeout=5)
        self.assertNotEqual(child.returncode, 0, stderr)
        self.assertIn('terminal incident changed during validation', stderr)

    def test_identical_inode_replacement_under_lock_refuses_release(self):
        path=self.record();packet=self.root/'packet';packet.write_bytes(RAW)
        lockpath=self.state/'.claimlock.mutex';fd=os.open(lockpath,os.O_CREAT|os.O_RDWR,0o600);fcntl.flock(fd,fcntl.LOCK_EX)
        env=os.environ.copy();env.update(BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0')
        child=subprocess.Popen([sys.executable,'-B',str(SUP/'task_terminal.py'),str(self.state),str(packet)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env=env)
        deadline=time.monotonic()+5
        try:
            while time.monotonic()<deadline:
                try:
                    if any(os.readlink(Path('/proc')/str(child.pid)/'fd'/name)==str(lockpath) for name in os.listdir(Path('/proc')/str(child.pid)/'fd')):break
                except (FileNotFoundError,PermissionError):pass
                time.sleep(.01)
            else:self.fail('release child did not open claim lock before deadline')
            old=path.stat().st_ino;replacement=path.with_suffix('.replacement');replacement.write_bytes(path.read_bytes());os.replace(replacement,path)
            self.assertNotEqual(old,path.stat().st_ino)
        finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
        _,stderr=child.communicate(timeout=5);self.assertNotEqual(child.returncode,0,stderr);self.assertEqual(json.loads(path.read_text())['admitted'],[])


if __name__ == '__main__':
    unittest.main()
