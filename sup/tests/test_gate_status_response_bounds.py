"""Bound GitHub response bodies at the status CLI boundary."""
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest.mock import patch

from sup.ci import gate_status

SHA = 'a' * 40
LIMIT = 1048576


class StatusFixture(BaseHTTPRequestHandler):
    status_body = b''
    calls = []

    def log_message(self, *_args):
        pass

    def send_body(self, body):
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.calls.append((self.command, self.path))
        self.send_body(b'{"id":42}')

    def do_POST(self):
        self.calls.append((self.command, self.path))
        size = int(self.headers.get('Content-Length', '0'))
        json.loads(self.rfile.read(size))
        if self.path.endswith('/access_tokens'):
            self.send_body(b'{"token":"fixture-token","permissions":{"statuses":"write"}}')
        else:
            self.send_body(self.status_body)

    def do_DELETE(self):
        self.calls.append((self.command, self.path))
        self.send_body(b'')


class GateStatusResponseBounds(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        config = Path(tmp.name) / 'pilot-gate'
        config.mkdir()
        os.chmod(config, 0o700)
        (config / 'client-id').write_text('Iv23liTESTCLIENT01\n')
        key = config / 'key.pem'
        key.write_bytes(b'fixture key')
        os.chmod(key, 0o600)
        self.config = str(config)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), StatusFixture)
        worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(self.server.shutdown)
        self.api = f'http://127.0.0.1:{self.server.server_port}'

    def run_cli(self, body):
        StatusFixture.status_body = body
        StatusFixture.calls = []
        fake_jwt = types.SimpleNamespace(encode=lambda *_args, **_kwargs: 'fixture-app-jwt')
        err = io.StringIO()
        with patch.object(gate_status, 'API', self.api), \
                patch.dict(sys.modules, {'jwt': fake_jwt}), \
                patch.dict(os.environ, {'PILOT_GATE_DIR': self.config,
                                        'no_proxy': '127.0.0.1,localhost',
                                        'NO_PROXY': '127.0.0.1,localhost'}), \
                patch('sys.stderr', err):
            result = gate_status.main([SHA, 'success', 'qualification complete'])
        return result, err.getvalue(), list(StatusFixture.calls)

    def assert_refused_and_revoked(self, body, message):
        result, stderr, calls = self.run_cli(body)
        self.assertEqual(result, 1)
        self.assertEqual(stderr, f'pilot-gate status not published: ValueError: {message}\n')
        self.assertIn(('DELETE', '/installation/token'), calls)

    def assert_accepted_and_revoked(self, body):
        result, stderr, calls = self.run_cli(body)
        self.assertEqual(result, 0)
        self.assertEqual(stderr, '')
        self.assertIn(('DELETE', '/installation/token'), calls)

    def valid_status(self):
        row = {'state': 'success', 'context': 'pilot-gate',
               'url': f'https://api.github.com/repos/{gate_status.REPO}/statuses/{SHA}'}
        return json.dumps(row, ensure_ascii=False).encode('utf-8')

    def test_limit_plus_one_refuses_before_json_and_revokes_token(self):
        body = self.valid_status() + b' ' * (LIMIT + 1 - len(self.valid_status()))
        self.assertEqual(len(body), LIMIT + 1)
        self.assert_refused_and_revoked(body, 'GitHub API response exceeds 1048576 bytes')

    def test_nonobject_status_body_refuses_exactly_and_revokes_token(self):
        for body in (b'[1]', b'null'):
            with self.subTest(body=body):
                self.assert_refused_and_revoked(body, 'GitHub API response must be a JSON object')

    def test_utf16_status_body_refuses_exactly_and_revokes_token(self):
        self.assert_refused_and_revoked(self.valid_status().decode().encode('utf-16'),
                                        'GitHub API response is not valid UTF-8')

    def test_invalid_utf8_status_body_refuses_exactly_and_revokes_token(self):
        body = self.valid_status().replace(b'"success"', b'"suc\xffess"')
        self.assert_refused_and_revoked(body, 'GitHub API response is not valid UTF-8')

    def test_valid_utf8_status_body_is_accepted(self):
        row = {'state': 'success', 'context': 'pilot-gate', 'description': 'café',
               'url': f'https://api.github.com/repos/{gate_status.REPO}/statuses/{SHA}'}
        self.assert_accepted_and_revoked(json.dumps(row, ensure_ascii=False).encode('utf-8'))

    def test_exact_limit_status_body_is_accepted(self):
        body = self.valid_status()
        body += b' ' * (LIMIT - len(body))
        self.assertEqual(len(body), LIMIT)
        self.assert_accepted_and_revoked(body)

    def test_empty_revoke_response_remains_accepted(self):
        self.assert_accepted_and_revoked(self.valid_status())


if __name__ == '__main__':
    unittest.main()
