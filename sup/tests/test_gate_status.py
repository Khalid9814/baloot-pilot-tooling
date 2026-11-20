"""Owner decision F-1: pilot-gate statuses are published only as the dedicated App, on an exact head."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'ci'))
import gate_status  # noqa: E402

SHA = 'a' * 40
SECRET_TOKEN = 'ghs_' + 'S' * 36


class Response(io.BytesIO):
    def __enter__(self): return self
    def __exit__(self, *exc): return False


class GateStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.conf = Path(tmp.name) / 'pilot-gate'; self.conf.mkdir(); os.chmod(self.conf, 0o700)
        (self.conf / 'client-id').write_text('Iv23liTESTCLIENT01\n')
        key = self.conf / 'key.pem'; key.write_bytes(b'-----BEGIN RSA PRIVATE KEY-----\nfake\n'); os.chmod(key, 0o600)
        self.calls = []
        fake_jwt = types.SimpleNamespace(encode=lambda payload, key, algorithm: (
            self.calls.append(('jwt', payload, algorithm)) or 'app.jwt'))
        patcher = patch.dict(sys.modules, {'jwt': fake_jwt}); patcher.start(); self.addCleanup(patcher.stop)

    def urlopen(self, req, timeout):
        body = json.loads(req.data) if req.data else None
        self.calls.append((req.get_method(), req.full_url, req.get_header('Authorization'), body))
        if req.full_url.endswith('/installation'):
            return Response(json.dumps({'id': 42}).encode())
        if req.full_url.endswith('/access_tokens'):
            return Response(json.dumps({'token': SECRET_TOKEN, 'permissions': {'statuses': 'write'}}).encode())
        if req.full_url.endswith('/installation/token'):
            return Response(b'')
        return Response(json.dumps({'state': body['state'], 'context': body['context'],
                                    'url': f'https://api.github.com/repos/{gate_status.REPO}/statuses/{SHA}'}).encode())

    def test_publishes_exact_context_with_installation_token_scoped_to_statuses(self):
        with patch.object(gate_status._OPENER,'open', side_effect=self.urlopen):
            gate_status.publish(SHA, 'success', 'ok', 'https://example.invalid/run', config_dir=self.conf)
        jwt_call = self.calls[0]
        self.assertEqual(jwt_call[2], 'RS256')
        self.assertEqual(jwt_call[1]['iss'], 'Iv23liTESTCLIENT01')
        self.assertLessEqual(jwt_call[1]['exp'] - jwt_call[1]['iat'], 600)
        method, url, auth, body = self.calls[2]
        self.assertTrue(url.endswith('/app/installations/42/access_tokens'))
        self.assertEqual(body, {'repositories': ['baloot-pilot-tooling'], 'permissions': {'statuses': 'write'}})
        method, url, auth, body = self.calls[3]
        self.assertEqual((method, url), ('POST', gate_status.API + f'/repos/{gate_status.REPO}/statuses/{SHA}'))
        self.assertEqual(auth, 'Bearer ' + SECRET_TOKEN)
        self.assertEqual(body['context'], 'pilot-gate')
        self.assertEqual(body['state'], 'success')
        self.assertEqual(self.calls[4][:3], ('DELETE', gate_status.API + '/installation/token', 'Bearer ' + SECRET_TOKEN))

    def test_refuses_short_or_uppercase_sha_and_unknown_state_before_any_request(self):
        for sha, state in (('a' * 39, 'success'), ('A' * 40, 'success'), (SHA, 'neutral')):
            with self.subTest(sha=sha, state=state), patch.object(gate_status._OPENER,'open') as opened:
                with self.assertRaises(ValueError):
                    gate_status.publish(sha, state, 'x', config_dir=self.conf)
                opened.assert_not_called()

    def test_key_readable_by_others_or_symlinked_config_is_refused(self):
        os.chmod(self.conf / 'key.pem', 0o640)
        with patch.object(gate_status._OPENER,'open') as opened, self.assertRaisesRegex(ValueError, 'chmod 600'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        opened.assert_not_called()
        os.chmod(self.conf / 'key.pem', 0o600)
        link = self.conf.parent / 'link'; link.symlink_to(self.conf)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=link)

    def test_invalid_client_id_is_refused(self):
        (self.conf / 'client-id').write_text('not-an-app\n')
        with patch.object(gate_status._OPENER,'open') as opened, self.assertRaisesRegex(ValueError, 'Client ID'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        opened.assert_not_called()

    def test_client_id_file_error_names_the_file(self):
        (self.conf / 'client-id').unlink()
        (self.conf / 'client-id').mkdir()
        with self.assertRaisesRegex(ValueError, 'client-id.*regular file'):
            gate_status._read_private(self.conf / 'client-id', secret=False)

    def test_cli_failure_reports_without_token_and_exits_nonzero(self):
        def failing(req, timeout):
            if req.full_url.endswith('/statuses/' + SHA):
                raise OSError('connection reset')
            return self.urlopen(req, timeout)
        err, out = io.StringIO(), io.StringIO()
        with patch.object(gate_status._OPENER,'open', side_effect=failing), patch.dict(os.environ, {'PILOT_GATE_DIR': str(self.conf)}), \
                patch('sys.stderr', err), patch('sys.stdout', out):
            rc = gate_status.main([SHA, 'failure', 'local qualification failed'])
        self.assertEqual(rc, 1)
        self.assertIn('not published', err.getvalue())
        self.assertNotIn(SECRET_TOKEN, err.getvalue() + out.getvalue())

    def test_status_mismatch_in_response_fails_closed(self):
        def wrong(req, timeout):
            if '/statuses/' in req.full_url:
                return Response(json.dumps({'state': 'pending', 'context': 'pilot-gate'}).encode())
            return self.urlopen(req, timeout)
        with patch.object(gate_status._OPENER,'open', side_effect=wrong), self.assertRaisesRegex(ValueError, 'did not record'):
            gate_status.publish(SHA, 'success', 'x', config_dir=self.conf)

    def test_failed_revocation_reports_type_without_token_and_returns_status(self):
        def failing_revoke(req, timeout):
            if req.full_url.endswith('/installation/token'):
                raise OSError('do not print this message')
            return self.urlopen(req, timeout)
        err = io.StringIO()
        with patch.object(gate_status._OPENER, 'open', side_effect=failing_revoke), patch('sys.stderr', err):
            row = gate_status.publish(SHA, 'success', 'ok', config_dir=self.conf)
        self.assertEqual(row, {'state': 'success', 'context': 'pilot-gate',
                               'url': f'https://api.github.com/repos/{gate_status.REPO}/statuses/{SHA}'})
        self.assertIn('revocation failed: OSError', err.getvalue())
        self.assertNotIn(SECRET_TOKEN, err.getvalue())
        self.assertNotIn('do not print this message', err.getvalue())

    def test_broken_stderr_does_not_replace_publish_result_or_status_error(self):
        class BrokenStderr:
            def write(self, _value):
                raise OSError('closed stderr')

            def flush(self):
                pass

        def revoke_fails(req, timeout):
            if req.full_url.endswith('/installation/token'):
                raise OSError('revocation unavailable')
            return self.urlopen(req, timeout)

        with patch.object(gate_status._OPENER, 'open', side_effect=revoke_fails), patch('sys.stderr', BrokenStderr()):
            row = gate_status.publish(SHA, 'success', 'ok', config_dir=self.conf)
        self.assertEqual(row, {'state': 'success', 'context': 'pilot-gate',
                               'url': f'https://api.github.com/repos/{gate_status.REPO}/statuses/{SHA}'})

        status_error = RuntimeError('status post failed')

        def status_fails(req, timeout):
            if '/statuses/' in req.full_url:
                raise status_error
            return revoke_fails(req, timeout)

        with patch.object(gate_status._OPENER, 'open', side_effect=status_fails), patch('sys.stderr', BrokenStderr()):
            with self.assertRaises(RuntimeError) as caught:
                gate_status.publish(SHA, 'success', 'ok', config_dir=self.conf)
        self.assertIs(caught.exception, status_error)


    def test_symlinked_key_file_and_widened_token_and_redirect_are_refused(self):
        real = self.conf / 'real.pem'; (self.conf / 'key.pem').rename(real)
        (self.conf / 'key.pem').symlink_to(real)
        with patch.object(gate_status._OPENER, 'open') as opened, self.assertRaisesRegex(ValueError, 'symlink'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        opened.assert_not_called()
        (self.conf / 'key.pem').unlink(); real.rename(self.conf / 'key.pem')

        def widened(req, timeout):
            if req.full_url.endswith('/access_tokens'):
                return Response(json.dumps({'token': SECRET_TOKEN, 'permissions': {'statuses': 'write', 'contents': 'write'}}).encode())
            return self.urlopen(req, timeout)
        with patch.object(gate_status._OPENER, 'open', side_effect=widened), self.assertRaisesRegex(ValueError, 'permissions differ'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        self.assertFalse(any('/statuses/' in c[1] for c in self.calls if c[0] == 'POST'))
        self.assertEqual(self.calls[-1][:2], ('DELETE', gate_status.API + '/installation/token'))  # refused token revoked

        handler = gate_status._NoRedirect()
        req = gate_status.urllib.request.Request(gate_status.API + '/x', headers={'Authorization': 'Bearer t'})
        response = io.BytesIO(b'redirect response')
        with self.assertRaises(gate_status.urllib.error.HTTPError) as caught:
            handler.redirect_request(req, response, 302, 'Found', {}, 'https://elsewhere.invalid/x')
        self.assertTrue(response.closed)
        self.assertNotIn('Bearer', str(caught.exception))

    def test_metadata_read_alongside_statuses_is_accepted(self):
        def with_metadata(req, timeout):
            if req.full_url.endswith('/access_tokens'):
                return Response(json.dumps({'token': SECRET_TOKEN, 'permissions': {'statuses': 'write', 'metadata': 'read'}}).encode())
            return self.urlopen(req, timeout)
        with patch.object(gate_status._OPENER, 'open', side_effect=with_metadata):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        self.assertEqual(self.calls[-1][0], 'DELETE')

    def test_group_or_world_accessible_config_directory_is_refused(self):
        os.chmod(self.conf, 0o750)
        with patch.object(gate_status._OPENER, 'open') as opened, self.assertRaisesRegex(ValueError, 'private directory'):
            gate_status.publish(SHA, 'pending', 'x', config_dir=self.conf)
        opened.assert_not_called()


if __name__ == '__main__':
    unittest.main()
