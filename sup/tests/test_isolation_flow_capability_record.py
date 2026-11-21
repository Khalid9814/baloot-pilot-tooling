import json
import os
import socket
import sys
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from isolation_flows import MAX_DB_CAPABILITY_BYTES, database_capability


class CapabilityRecord(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.workspace = Path(self.temp.name)
        self.repo = self.workspace / 'repo'
        self.repo.mkdir()
        self.directory = self.workspace / 'pgsocket'
        self.directory.mkdir()
        self.port = 5544
        self.database = 'baloot_tmp_prep1'
        environment = patch.dict(os.environ, {
            'DATABASE_URL': 'postgresql://baloot_ci:baloot_ci@127.0.0.1:5544/baloot_tmp_prep1?schema=public',
            'BALOOT_LOCAL_PG_PORT': '5544',
        })
        environment.start()
        self.addCleanup(environment.stop)
        self.socket_path = self.directory / f'.s.PGSQL.{self.port}'
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(str(self.socket_path))
        self.addCleanup(self.listener.close)

    def record(self, **changes):
        row = dict(version=1, workspace=str(self.workspace), directory=str(self.directory),
                   database=self.database, port=self.port, owner_uid=os.getuid())
        row.update(changes)
        return row

    def write(self, row):
        (self.workspace / 'disposable-db.json').write_text(json.dumps(row))

    def refused(self, message):
        with self.assertRaisesRegex(ValueError, '^' + message.replace('(', r'\(').replace(')', r'\)') + '$'):
            database_capability(self.workspace, self.repo)

    def test_missing_record_returns_no_grant(self):
        self.assertIsNone(database_capability(self.workspace, self.repo))

    def test_valid_record_returns_real_socket_and_connection_environment(self):
        self.write(self.record())
        cap = database_capability(self.workspace, self.repo)
        self.assertEqual(cap['mounts'][0]['source'], str(self.socket_path))
        self.assertEqual(cap['environment']['PGHOST'], str(self.directory))
        self.assertEqual(cap['environment']['PGPORT'], str(self.port))
        self.assertEqual(cap['environment']['PGDATABASE'], self.database)

    def test_symlink_valid_record_refused(self):
        target = self.workspace / 'valid.json'
        target.write_text(json.dumps(self.record()))
        (self.workspace / 'disposable-db.json').symlink_to(target)
        self.refused('database capability is a symlink (ELOOP)')

    def test_dangling_symlink_refused(self):
        (self.workspace / 'disposable-db.json').symlink_to(self.workspace / 'absent')
        self.refused('database capability is a symlink (ELOOP)')

    def test_fifo_refused(self):
        os.mkfifo(self.workspace / 'disposable-db.json')
        code = ('import sys\nfrom isolation_flows import database_capability\n'
                'try:\n    database_capability(sys.argv[1], sys.argv[2])\n'
                'except ValueError as exc:\n    print(exc)\n')
        env = dict(os.environ, PYTHONPATH=str(SUP) + os.pathsep + os.environ.get('PYTHONPATH', ''))
        result = subprocess.run([sys.executable, '-c', code, str(self.workspace), str(self.repo)],
                                capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'database capability is not regular')

    def test_malformed_record_refused(self):
        (self.workspace / 'disposable-db.json').write_bytes(b'{')
        self.refused('database capability malformed')

    def test_exact_limit_record_is_decoded(self):
        raw = json.dumps(self.record()).encode()
        raw += b' ' * (MAX_DB_CAPABILITY_BYTES - len(raw))
        (self.workspace / 'disposable-db.json').write_bytes(raw)
        self.assertEqual(database_capability(self.workspace, self.repo)['environment']['PGPORT'], str(self.port))

    def test_over_limit_record_refused(self):
        raw = json.dumps(self.record()).encode()
        raw += b' ' * (MAX_DB_CAPABILITY_BYTES + 1 - len(raw))
        (self.workspace / 'disposable-db.json').write_bytes(raw)
        self.refused('database capability too large')

    def test_wrong_owner_refused(self):
        self.write(self.record(owner_uid=os.getuid() + 1))
        self.refused('database capability not owned')

    def test_wrong_workspace_refused(self):
        self.write(self.record(workspace='/other'))
        self.refused('database capability workspace mismatch')

    def test_repo_path_mismatch_refused(self):
        self.write(self.record())
        with self.assertRaisesRegex(ValueError, '^database capability workspace mismatch$'):
            database_capability(self.workspace, self.workspace / 'other-repo')

    def test_out_of_scope_directory_refused(self):
        outside = self.workspace.parent / 'outside-pg'
        outside.mkdir()
        self.addCleanup(outside.rmdir)
        self.write(self.record(directory=str(outside)))
        self.refused('database capability directory outside workspace')

    def test_invalid_socket_refused(self):
        self.listener.close()
        self.socket_path.unlink()
        self.write(self.record())
        self.refused('database capability socket unavailable')

    def test_regular_file_at_socket_path_refused(self):
        self.listener.close()
        self.socket_path.unlink()
        self.socket_path.write_text('not a socket')
        self.write(self.record())
        self.refused('database capability socket unavailable')


if __name__ == '__main__':
    unittest.main()
