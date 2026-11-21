import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from isolation_flows import database_capability


class MetadataBinding(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir='/tmp', prefix='i-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / 'W'
        self.workspace.mkdir()
        self.repo = self.workspace / 'repo'
        self.repo.mkdir()
        self.socket_dir = self.workspace / 'pgsocket'
        self.socket_dir.mkdir()
        self.port = 5544
        self.database = 'baloot_tmp_prep1'
        self.listener = socket.socket(socket.AF_UNIX)
        self.socket_path = self.socket_dir / f'.s.PGSQL.{self.port}'
        self.listener.bind(str(self.socket_path))
        self.addCleanup(self.listener.close)
        self.record_path = self.workspace / 'disposable-db.json'
        self.write_record()
        self.env = {
            'DATABASE_URL': 'postgresql://baloot_ci:baloot_ci@127.0.0.1:5544/baloot_tmp_prep1?schema=public',
            'BALOOT_LOCAL_PG_PORT': '5544',
        }

    def record(self, **changes):
        row = dict(version=1, workspace=str(self.workspace), directory=str(self.socket_dir),
                   database=self.database, port=self.port, owner_uid=os.getuid())
        row.update(changes)
        return row

    def write_record(self, row=None):
        self.record_path.write_text(json.dumps(row or self.record()))

    def capability(self, environment=None):
        with patch.dict(os.environ, environment or {}, clear=False):
            return database_capability(self.workspace, self.repo)

    def refused(self, reason, environment=None):
        with self.assertRaisesRegex(ValueError, '^' + reason.replace('(', r'\(').replace(')', r'\)') + '$'):
            self.capability(environment)

    def test_directory_run_binding_refuses_another_permitted_child(self):
        other = self.workspace / 'pg'
        other.mkdir()
        other_socket = socket.socket(socket.AF_UNIX)
        other_socket.bind(str(other / f'.s.PGSQL.{self.port}'))
        self.addCleanup(other_socket.close)
        self.write_record(self.record(directory=str(other)))
        self.refused('database capability directory is not the selected run socket', self.env)

    def test_database_and_port_bindings_are_independent(self):
        cases = (
            (self.env['DATABASE_URL'].replace('baloot_tmp_prep1', 'baloot_tmp_prep2'), '5544'),
            ('postgresql://baloot_ci:baloot_ci@127.0.0.1:5545/baloot_tmp_prep1?schema=public', '5544'),
            (self.env['DATABASE_URL'], '5545'),
        )
        for url, port in cases:
            with self.subTest(url=url, port=port):
                self.refused('database capability identity differs from selected environment',
                             {'DATABASE_URL': url, 'BALOOT_LOCAL_PG_PORT': port})

    def test_database_url_requires_postgresql_and_local_host(self):
        base_url = self.env['DATABASE_URL']
        cases = (
            ('postgres scheme', base_url.replace('postgresql://', 'postgres://', 1), False),
            ('mysql scheme', base_url.replace('postgresql://', 'mysql://', 1), False),
            ('numeric remote host', base_url.replace('127.0.0.1', '10.0.0.5', 1), False),
            ('named remote host', base_url.replace('127.0.0.1', 'example.com', 1), False),
            ('IPv6 loopback host', base_url.replace('127.0.0.1', '[::1]', 1), False),
            ('localhost host', base_url.replace('127.0.0.1', 'localhost', 1), True),
            ('IPv4 loopback host', base_url, True),
        )
        for label, url, accepted in cases:
            with self.subTest(case=label):
                environment = dict(self.env, DATABASE_URL=url)
                if accepted:
                    self.assertIsNotNone(self.capability(environment))
                else:
                    self.refused('database capability selected environment unavailable', environment)

    def test_environment_absence_does_not_wedge_existing_record(self):
        with patch.dict(os.environ, {'DATABASE_URL': '', 'BALOOT_LOCAL_PG_PORT': ''}):
            os.environ.pop('DATABASE_URL')
            os.environ.pop('BALOOT_LOCAL_PG_PORT')
            self.assertIsNone(database_capability(self.workspace, self.repo))
        self.refused('database capability selected environment unavailable',
                     {'DATABASE_URL': self.env['DATABASE_URL']})

    def test_json_shapes_and_deep_nesting_are_malformed(self):
        for payload in (b'[]', json.dumps(self.record(port='5544')).encode(), b'[' * 16000):
            with self.subTest(length=len(payload)):
                self.record_path.write_bytes(payload)
                self.refused('database capability malformed', self.env)

    def prepare_cli(self):
        """Copy the launcher root and provision only the files its real CLI needs."""
        copied_sup = self.root / 'pilot' / 'sup'
        shutil.copytree(SUP, copied_sup, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        pilot = copied_sup.parent
        (pilot / 'heavy.sh').write_text('#!/bin/sh\n')
        (pilot / 'hooks').mkdir()
        (pilot / '.gate.lock').touch()
        (pilot / '.gate.lock.2').touch()
        state = self.root / 'state'
        state.mkdir()
        (state / 'isolation-mode').write_text('enforce\n')
        home = self.root / 'home'
        (home / '.npm-global/lib/node_modules/@openai/codex/bin').mkdir(parents=True)
        (home / '.npm-global/lib/node_modules/@openai/codex/bin/codex.js').write_text('')
        (home / '.codex').mkdir()
        (home / '.codex/auth.json').write_text('{}')
        (home / '.codex/config.toml').write_text('')
        (home / '.cache/baloot-gate-slots').mkdir(parents=True)
        subprocess.run(['git', 'init', '-q'], cwd=self.repo, check=True)
        subprocess.run(['git', 'config', 'user.email', 'fixture@example.invalid'], cwd=self.repo, check=True)
        subprocess.run(['git', 'config', 'user.name', 'Fixture'], cwd=self.repo, check=True)
        (self.repo / 'tracked.txt').write_text('fixture\n')
        subprocess.run(['git', 'add', 'tracked.txt'], cwd=self.repo, check=True)
        subprocess.run(['git', 'commit', '-qm', 'fixture'], cwd=self.repo, check=True)
        return copied_sup / 'isolate.py', pilot, home, state

    def invoke_cli(self, row=None, environment=None):
        launcher, pilot, home, state = self.prepare_cli()
        self.write_record(row or self.record())
        output = self.root / 'OUT'
        env = {key: value for key, value in os.environ.items()
               if key not in ('DATABASE_URL', 'BALOOT_LOCAL_PG_PORT', 'BALOOT_HOST', 'BALOOT2_SHADOW')}
        env.update(HOME=str(home), PILOT_ISOLATION_STATE=str(state),
                   PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(pilot / 'sup'))
        env.update(environment or {})
        result = subprocess.run([
            sys.executable, '-B', str(launcher), '--prove', '--flow', 'prep-implementation',
            '--workspace', str(self.workspace), '--docs', '--', 'codex', 'exec',
            '-s', 'workspace-write', '-C', str(self.repo), '-o', str(output), '-',
        ], cwd=self.root, env=env, text=True, capture_output=True, timeout=30)
        escalation = next(state.glob('ESCALATE-isolation-*'), None)
        receipt = json.loads(next((state / 'isolation').glob('*/receipt.json')).read_text())
        config = json.loads(next((state / 'isolation').glob('*/config.json')).read_text())
        reason = escalation.read_text().splitlines()[-1] if escalation else receipt['reason']
        return result, reason, receipt, config

    def test_valid_producer_tuple_reaches_real_cli_config(self):
        result, reason, receipt, config = self.invoke_cli(environment=self.env)
        self.assertIn('database_capability', config)
        self.assertFalse(receipt['reason'].startswith('database capability'))

    def test_wrong_directory_refusal_is_recorded_by_real_cli(self):
        other = self.workspace / 'pg'
        other.mkdir()
        row = self.record(directory=str(other))
        _, reason, receipt, _ = self.invoke_cli(row, self.env)
        self.assertEqual(reason, 'database capability directory is not the selected run socket')
        self.assertEqual(receipt['reason'], reason)


if __name__ == '__main__':
    unittest.main()
