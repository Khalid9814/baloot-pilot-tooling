"""Durable publication checks for claim generation and process identities."""
import json
import os
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLAIM = ROOT / 'sup' / 'claim.sh'


class ClaimPublication(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.hook = self.root / 'sitecustomize.py'
        self.hook.write_text(textwrap.dedent('''\
            import json, os, sys
            from pathlib import Path
            log = os.environ.get('CLAIM_EVENTS')
            def event(kind, path):
                if log:
                    with open(log, 'a') as f: f.write(json.dumps([kind, str(path)])+'\\n')
            original_fsync = os.fsync
            directory_calls = {}
            def fsync(fd):
                try: path = os.readlink('/proc/self/fd/'+str(fd))
                except OSError: path = ''
                name = Path(path).name
                target = os.environ.get('CLAIM_FAIL_TARGET')
                stage = os.environ.get('CLAIM_FAIL_STAGE')
                if target and name.startswith('.'+target) and stage == 'file_fsync': raise OSError('injected file fsync')
                identity_save = target == 'identity.json' and (sys.argv[1:2] == ['save'] or sys.argv[2:3] == ['sknana'])
                if ((target == 'generation' or identity_save) and
                    path.endswith('/claimlock-741') and stage == 'dir_fsync'):
                    directory_calls[path] = directory_calls.get(path, 0) + 1
                    expected_call = int(os.environ.get('CLAIM_FAIL_DIR_CALL', '1'))
                    if directory_calls[path] == expected_call: raise OSError('injected '+target+' directory fsync')
                event('fsync', path); return original_fsync(fd)
            os.fsync = fsync
            original_replace = os.replace
            def replace(src, dst):
                target = os.environ.get('CLAIM_FAIL_TARGET')
                if target and Path(dst).name == target and os.environ.get('CLAIM_FAIL_STAGE') == 'replace': raise OSError('injected replace')
                event('replace', src); return original_replace(src, dst)
            os.replace = replace
        '''))
        self.events = self.root / 'events.jsonl'

    def run_claim(self, host='khalidWorks', boot='', created='', extra=None):
        env = dict(os.environ, BALOOT_STATE=str(self.state), BALOOT_HOST='khalidWorks',
                   BALOOT2_SHADOW='0', PYTHONPATH=str(self.root), CLAIM_EVENTS=str(self.events))
        if extra:
            env.update(extra)
        return subprocess.run(['bash', str(CLAIM), 'claim', '741', host, str(os.getpid()), boot, created],
                              env=env, capture_output=True, text=True, check=False)

    def rows(self):
        return [json.loads(line) for line in self.events.read_text().splitlines()] if self.events.exists() else []

    def assert_publication(self, target):
        rows = self.rows()
        publications = [(i, path) for i, (kind, path) in enumerate(rows)
                        if kind == 'replace' and Path(path).name.startswith('.'+target)]
        self.assertTrue(publications, rows)
        for index, temp_path in publications:
            self.assertEqual(Path(temp_path).parent, self.state / 'claimlock-741')
            self.assertTrue(any(kind == 'fsync' and Path(path).name.startswith('.'+target)
                                for kind, path in rows[:index]), rows)
            self.assertGreater(index+1, 0)
            self.assertEqual(rows[index+1], ['fsync', str(self.state/'claimlock-741')], rows)

    def test_MUTATION_CLAIM_DIRECT_WRITE_generation(self):
        result = self.run_claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip())
        self.assert_publication('generation')

    def test_MUTATION_CLAIM_DIRECT_WRITE_local_identity(self):
        result = self.run_claim()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_publication('identity.json')
        identity = json.loads((self.state/'claimlock-741'/'identity.json').read_text())
        self.assertEqual(set(identity), {'pid', 'boot', 'created'})

    def test_MUTATION_CLAIM_DIRECT_WRITE_sknana_identity(self):
        result = self.run_claim('sknana', 'remote-boot', '123.5')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_publication('identity.json')
        identity = json.loads((self.state/'claimlock-741'/'identity.json').read_text())
        self.assertEqual(set(identity), {'pid', 'boot', 'created', 'observed'})
        self.assertEqual(identity['boot'], 'remote-boot')

    def test_MUTATION_CLAIM_NOT_DURABLE(self):
        for host, boot, created in [('khalidWorks', '', ''), ('sknana', 'remote-boot', '123.5')]:
            if self.state.joinpath('claimlock-741').exists():
                import shutil
                shutil.rmtree(self.state/'claimlock-741')
            self.events.unlink(missing_ok=True)
            result = self.run_claim(host, boot, created)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assert_publication('generation')
            self.assert_publication('identity.json')

    def test_MUTATION_CLAIM_PUBLICATION_ERROR_IGNORED(self):
        for target, stage in [('generation', 'file_fsync'), ('generation', 'replace'),
                              ('generation', 'dir_fsync')]:
            with self.subTest(target=target, stage=stage):
                result = self.run_claim(extra={'CLAIM_FAIL_TARGET': target, 'CLAIM_FAIL_STAGE': stage})
                self.assertNotEqual(result.returncode, 0, (target, stage, result.stdout, result.stderr))
                self.assertEqual(result.stdout, '', (target, stage, result.stdout))
                self.assertFalse((self.state/'claimlock-741').exists())

    def test_MUTATION_CLAIM_IDENTITY_PUBLICATION_ERROR_IGNORED(self):
        for host, boot, created in [('khalidWorks', '', ''), ('sknana', 'remote-boot', '123.5')]:
            for stage in ('file_fsync', 'replace', 'dir_fsync'):
                with self.subTest(host=host, stage=stage):
                    import shutil
                    shutil.rmtree(self.state/'claimlock-741', ignore_errors=True)
                    self.events.unlink(missing_ok=True)
                    result = self.run_claim(host, boot, created, extra={
                        'CLAIM_FAIL_TARGET': 'identity.json', 'CLAIM_FAIL_STAGE': stage,
                        'CLAIM_FAIL_DIR_CALL': '2' if host == 'sknana' else '1'})
                    self.assertNotEqual(result.returncode, 0, (host, stage, result.stdout, result.stderr))
                    self.assertEqual(result.stdout, '', (host, stage, result.stdout))
                    self.assertFalse((self.state/'claimlock-741').exists())


if __name__ == '__main__':
    unittest.main()
