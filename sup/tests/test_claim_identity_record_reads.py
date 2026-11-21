"""Claim retirement reads each custody record through the bounded reader."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from claim_identity import MAX_RUNTIME_JSON_BYTES


class ClaimRecordReads(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / 'state'
        self.state.mkdir()
        self.pr = 731
        self.pid = 999999999
        self.saved = dict(pid=self.pid, boot='old-boot', created=1.0)
        self.holder = f'khalidWorks {self.pid}\n'.encode()
        self.identity = json.dumps(self.saved).encode()
        self.working = str(self.pid).encode()

    def files(self, holder=None, identity=None, working=None, *, missing_identity=False):
        claim = self.state / f'claimlock-{self.pr}'
        claim.mkdir()
        (claim / 'holder').write_bytes(self.holder if holder is None else holder)
        if not missing_identity:
            (claim / 'identity.json').write_bytes(self.identity if identity is None else identity)
        if working is not None:
            (self.state / f'working-{self.pr}').write_bytes(working)
        return claim

    def run_cli(self, *, timeout=5, pythonpath=None):
        env = dict(os.environ, BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        if pythonpath is not None:
            env['PYTHONPATH'] = str(pythonpath)
        else:
            env.pop('PYTHONPATH', None)
        proc = subprocess.Popen(['bash', str(SUP / 'claim.sh'), 'claim', str(self.pr),
                                 'khalidWorks', str(os.getpid())], env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               text=True, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.communicate()
            self.fail('claim subprocess timed out')
        return proc.returncode, out, err

    def custody_snapshot(self):
        def item(path):
            if path.is_symlink(): return ('symlink', os.readlink(path))
            if path.is_file(): return ('file', path.read_bytes())
            if path.is_dir(): return ('directory', tuple(sorted(
                (child.name, item(child)) for child in path.iterdir())))
            if path.exists(): return ('other', path.lstat().st_mode)
            return None
        names = (f'claimlock-{self.pr}', f'working-{self.pr}')
        return {name: item(self.state / name) for name in names}

    def refused(self):
        before = self.custody_snapshot()
        code, out, err = self.run_cli()
        self.assertEqual((code, out, err), (1, '', ''))
        self.assertTrue((self.state / f'claimlock-{self.pr}').is_dir())
        self.assertEqual(self.custody_snapshot(), before)

    def retired(self):
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertEqual(err, '')
        current = self.state / f'claimlock-{self.pr}'
        self.assertEqual((current / 'holder').read_text().strip(), f'khalidWorks {os.getpid()}')
        working = self.state / f'working-{self.pr}'
        self.assertFalse(working.exists())
        import shutil
        shutil.rmtree(current)

    def test_holder_no_follow_limit_and_regular_controls(self):
        target = self.state / 'target'; target.write_bytes(self.holder)
        claim = self.files(identity=self.identity)
        (claim / 'holder').unlink(); (claim / 'holder').symlink_to(target)
        self.refused()
        self.state.joinpath(f'claimlock-{self.pr}').rename(self.state / 'unused')
        self.pr += 1; self.files(holder=self.holder, identity=self.identity); self.retired()
        self.pr += 1
        padded = f'khalidWorks {self.pid}'.encode() + b' ' * (512 - len(f'khalidWorks {self.pid}'))
        self.files(holder=padded + b' ', identity=self.identity); self.refused()
        self.pr += 1; self.files(holder=padded, identity=self.identity); self.retired()

    def test_identity_no_follow_limits_shape_and_missing_recovery(self):
        target = self.state / 'target'; target.write_bytes(self.identity)
        claim = self.files()
        (claim / 'identity.json').unlink(); (claim / 'identity.json').symlink_to(target)
        self.refused()
        for malformed in (b'[]', b'"x"'):
            self.pr += 1; self.files(identity=malformed); self.refused()
        oversized = self.identity[:-1] + b' ' * (4097 - len(self.identity)) + b'}'
        self.pr += 1; self.files(identity=oversized); self.refused()
        valid = dict(self.saved)
        invalid = []
        for key, values in (('pid', [None, '999999999', 0]),
                            ('boot', [None, 7, '']),
                            ('created', [None, '1.0', [], float('inf')])):
            for value in values:
                record = dict(valid); record[key] = value
                raw = json.dumps(record, allow_nan=True).encode()
                invalid.append(raw)
            missing = dict(valid); del missing[key]
            invalid.append(json.dumps(missing).encode())
        for raw in invalid:
            self.pr += 1; self.files(identity=raw); self.refused()
        # A dangling working link is custody too; refusal must preserve it.
        self.pr += 1; self.files()
        working = self.state / f'working-{self.pr}'
        working.symlink_to(self.state / 'absent-working-target')
        self.refused()
        exact = self.identity[:-1] + b' ' * (4096 - len(self.identity)) + b'}'
        self.pr += 1; self.files(identity=exact); self.retired()
        self.pr += 1; self.files(missing_identity=True); self.retired()
        self.pr += 1; self.files(identity=b'{'); self.refused()

    def test_working_no_follow_dangling_mismatch_and_limit(self):
        target = self.state / 'target'; target.write_bytes(self.working)
        self.files(working=self.working)
        path = self.state / f'working-{self.pr}'; path.unlink(); path.symlink_to(target)
        self.refused()
        self.pr += 1; self.files(working=self.working)
        path = self.state / f'working-{self.pr}'; path.unlink(); path.symlink_to(self.state / 'missing')
        self.refused()
        self.pr += 1
        over = self.working + b' ' * (MAX_RUNTIME_JSON_BYTES + 1 - len(self.working))
        self.files(working=over); self.refused()
        self.pr += 1; exact = self.working + b' ' * (MAX_RUNTIME_JSON_BYTES - len(self.working))
        self.files(working=exact); self.retired()
        self.pr += 1; other = str(os.getpid()).encode(); self.files(working=other); self.refused()

    def test_fifo_holder_identity_and_working_refuse_without_blocking(self):
        for site in ('holder', 'identity.json', 'working'):
            with self.subTest(site=site):
                if site == 'working': self.files(working=self.working)
                else:
                    claim = self.files()
                    (claim / site).unlink(); os.mkfifo(claim / site)
                if site == 'working':
                    working = self.state / f'working-{self.pr}'
                    working.unlink(); os.mkfifo(working)
                self.refused()
                self.pr += 1
                if site == 'working': self.files(working=self.working)
                else: self.files()
                self.retired()
                self.pr += 1

    def test_capture_once_uses_the_bytes_read_before_path_replacement(self):
        self.files()
        identity_path = self.state / f'claimlock-{self.pr}' / 'identity.json'
        hook = Path(self.tmp.name) / 'hook'; hook.mkdir()
        (hook / 'sitecustomize.py').write_text(
            'import os\n_real_open=os.open\n_real_close=os.close\n_target='+repr(str(identity_path))+'\n_seen=set()\n_done=False\n'
            'def op(path, flags, *args, **kwargs):\n'
            ' fd=_real_open(path,flags,*args,**kwargs)\n'
            ' if os.fspath(path)==_target: _seen.add(fd)\n'
            ' return fd\n'
            'def cl(fd):\n'
            ' global _done\n'
            ' _real_close(fd)\n'
            ' if fd in _seen and not _done:\n'
            '  _done=True\n  os.replace(_target,_target+".saved")\n'
            '  new=_real_open(_target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)\n'
            '  os.write(new,b"{")\n  _real_close(new)\n'
            'os.open=op\nos.close=cl\n')
        code, out, err = self.run_cli(pythonpath=hook)
        self.assertEqual(code, 0, err)
        self.assertEqual(err, '')
        self.assertFalse((self.state / f'claimlock-{self.pr}/identity.json.saved').exists())
        import shutil
        shutil.rmtree(self.state / f'claimlock-{self.pr}')

    def test_ancestor_symlink_is_supported(self):
        real = self.state / 'real'; real.mkdir()
        alias = self.state / 'alias'; alias.symlink_to(real, target_is_directory=True)
        self.state = alias / 'nested'; self.state.mkdir()
        self.files(); self.retired()

    def run_standalone(self, pr, *, timeout=5):
        code = ('import sys;sys.path.insert(0,' + repr(str(SUP)) + ');'
                'from claim_identity import retire_dead;sys.exit(0 if retire_dead(' +
                repr(str(self.state)) + ',' + str(pr) + ') else 1)')
        env = dict(os.environ); env.pop('PYTHONPATH', None)
        proc = subprocess.Popen([sys.executable, '-B', '-c', code], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL); proc.communicate()
            self.fail('standalone reader subprocess timed out')
        return proc.returncode, out, err

    def test_standalone_working_reads_are_bounded_and_fail_closed(self):
        standalone = self.state / 'working-900'; pr = 900
        payload = json.dumps(dict(host='khalidWorks', pid=self.pid, boot='old-boot', created=1.0)).encode()
        for raw in (b'{', b'[' * 20000):
            standalone.write_bytes(raw)
            before = standalone.read_bytes()
            result = self.run_standalone(pr)
            self.assertEqual(result, (1, b'', b''))
            self.assertEqual(standalone.read_bytes(), before)
        standalone.unlink(); standalone.symlink_to(self.state / 'target')
        (self.state / 'target').write_bytes(payload)
        result = self.run_standalone(pr)
        self.assertEqual(result, (1, b'', b''))
        self.assertTrue(standalone.is_symlink())
        self.assertEqual(os.readlink(standalone), str(self.state / 'target'))
        standalone.unlink(); standalone.symlink_to(self.state / 'missing-target')
        result = self.run_standalone(pr)
        self.assertEqual(result, (1, b'', b''))
        self.assertTrue(standalone.is_symlink())
        self.assertEqual(os.readlink(standalone), str(self.state / 'missing-target'))
        standalone.unlink()
        standalone.write_bytes(payload + b' ' * (MAX_RUNTIME_JSON_BYTES + 1 - len(payload)))
        result = self.run_standalone(pr)
        self.assertEqual(result, (1, b'', b''))
        self.assertEqual(standalone.stat().st_size, MAX_RUNTIME_JSON_BYTES + 1)
        exact = payload + b' ' * (MAX_RUNTIME_JSON_BYTES - len(payload))
        standalone.write_bytes(exact)
        result = self.run_standalone(pr)
        self.assertEqual(result, (0, b'', b''))
        self.assertFalse(standalone.exists())
        os.mkfifo(standalone)
        result = self.run_standalone(pr, timeout=3)
        self.assertEqual(result, (1, b'', b''))
        self.assertTrue(standalone.exists())
        standalone.unlink(); standalone.write_bytes(payload)
        result = self.run_standalone(pr)
        self.assertEqual(result, (0, b'', b''))
        self.assertFalse(standalone.exists())



if __name__ == '__main__':
    unittest.main()
