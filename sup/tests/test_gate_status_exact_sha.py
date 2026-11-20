"""Exercise CLI publication against GitHub-shaped loopback responses."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import gate_status  # noqa: E402

SHA = 'a' * 40
OTHER_SHA = 'b' * 40


class GitHubFixture(BaseHTTPRequestHandler):
    scenario = 'matching'
    calls = []

    def log_message(self, *_args):
        pass

    def _send(self, payload):
        body = json.dumps(payload).encode() if payload is not None else b''
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.calls.append((self.command, self.path))
        self._send({'id': 42})

    def do_POST(self):
        self.calls.append((self.command, self.path))
        size = int(self.headers.get('Content-Length', '0'))
        request = json.loads(self.rfile.read(size))
        if self.path.endswith('/access_tokens'):
            self._send({'token': 'fixture-token', 'permissions': {'statuses': 'write'}})
            return
        result = {'state': request['state'], 'context': request['context']}
        if self.scenario != 'missing_url':
            response_sha = OTHER_SHA if self.scenario == 'mismatched_url' else SHA
            result['url'] = f'https://api.github.com/repos/{gate_status.REPO}/statuses/{response_sha}'
        if self.scenario == 'wrong_context':
            result['context'] = 'other-context'
        if self.scenario == 'wrong_state':
            result['state'] = 'pending'
        self._send(result)

    def do_DELETE(self):
        self.calls.append((self.command, self.path))
        self._send(None)


class GateStatusExactSha(unittest.TestCase):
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

    def run_cli(self, scenario):
        GitHubFixture.scenario = scenario
        GitHubFixture.calls = []
        server = ThreadingHTTPServer(('127.0.0.1', 0), GitHubFixture)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(server.server_close)
        self.addCleanup(worker.join, 2)
        self.addCleanup(server.shutdown)
        fake_jwt = types.SimpleNamespace(encode=lambda *_args, **_kwargs: 'fixture-app-jwt')
        app_url = f'http://127.0.0.1:{server.server_port}'
        with patch.object(gate_status, 'API', app_url), \
                patch.dict(sys.modules, {'jwt': fake_jwt}), \
                patch.dict(os.environ, {'PILOT_GATE_DIR': self.config,
                                        'no_proxy': '127.0.0.1,localhost',
                                        'NO_PROXY': '127.0.0.1,localhost'}):
            result = gate_status.main([SHA, 'success', 'qualification complete'])
        return result, list(GitHubFixture.calls)

    def test_matching_response_url_sha_succeeds_and_revokes_token(self):
        result, calls = self.run_cli('matching')
        self.assertEqual(result, 0)
        self.assertIn(('POST', f'/repos/{gate_status.REPO}/statuses/{SHA}'), calls)
        self.assertIn(('DELETE', '/installation/token'), calls)

    def test_missing_or_mismatched_url_sha_fails_and_revokes_token(self):
        for scenario in ('missing_url', 'mismatched_url'):
            with self.subTest(scenario=scenario):
                result, calls = self.run_cli(scenario)
                self.assertEqual(result, 1)
                self.assertIn(('POST', f'/repos/{gate_status.REPO}/statuses/{SHA}'), calls)
                self.assertIn(('DELETE', '/installation/token'), calls)

    def test_context_and_state_mismatches_still_fail(self):
        for scenario in ('wrong_context', 'wrong_state'):
            with self.subTest(scenario=scenario):
                result, calls = self.run_cli(scenario)
                self.assertEqual(result, 1)
                self.assertIn(('DELETE', '/installation/token'), calls)


if __name__ == '__main__':
    unittest.main()
