"""Refused egress is evidence; unbound or unlogged egress is not."""
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events, seal, verify
from isolation_policy import digest
from isolation_proxy import Handler, Proxy
from sup.tests.test_isolation import fixture_config, hello


class ProxyProofTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        # Keep real evidence writing, resolution, handler and shutdown policy;
        # replace only the listening socket and upstream/resolver boundaries.
        with patch('socketserver.ThreadingUnixStreamServer.__init__', return_value=None):
            self.proxy = Proxy(self.root / 'socket', self.root / 'proxy.jsonl',
                               'dns', 'hash', {'api.anthropic.com'})
        self.addCleanup(lambda: self.proxy.file.close())
        self.client = Mock()
        self.client.recv.side_effect = io.BytesIO(
            b'CONNECT api.anthropic.com:443 HTTP/1.1\r\n\r\n' +
            hello('api.anthropic.com')).read

    def finish(self):
        with patch.object(self.proxy, 'shutdown'), patch.object(self.proxy, 'server_close'):
            self.proxy.stop()
        return [json.loads(s) for s in (self.root / 'proxy.jsonl').read_text().splitlines()]

    def test_resolver_timeout_then_refusal_completes_ok(self):
        with patch('isolation_proxy.DNS_TIMEOUT', 0), \
                patch('isolation_proxy.subprocess.Popen') as child, \
                patch('isolation_proxy.socket.socket') as remote:
            Handler(self.client, None, self.proxy)
        child.assert_called_once()
        remote.assert_not_called()
        rows = self.finish()
        self.assertEqual([r['event'] for r in rows],
                         ['start', 'resolver_incomplete', 'transport_error', 'complete'])
        self.assertEqual(rows[1]['reason'], 'TimeoutError')
        self.assertEqual(rows[2]['decision'], 'error')
        self.assertIn(b'403', self.client.sendall.call_args.args[0])
        self.assertTrue(rows[-1]['ok'])

    def test_resolver_failure_then_refusal_completes_ok(self):
        with patch('isolation_proxy.subprocess.Popen', side_effect=OSError('resolver failed')), \
                patch('isolation_proxy.socket.socket') as remote:
            Handler(self.client, None, self.proxy)
        remote.assert_not_called()
        rows = self.finish()
        self.assertEqual(rows[1]['event'], 'resolver_incomplete')
        self.assertTrue(rows[-1]['ok'])

    def upstream(self, remote):
        return patch('isolation_proxy.socket.socket', return_value=remote)

    def addresses(self):
        return patch.object(self.proxy, 'resolve', return_value=[
            (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))])

    def test_transport_error_after_refusal_completes_ok(self):
        for error in (ConnectionRefusedError(), TimeoutError()):
            with self.subTest(error=type(error).__name__):
                remote = Mock()
                remote.connect.side_effect = error
                self.client.recv.side_effect = io.BytesIO(
                    b'CONNECT api.anthropic.com:443 HTTP/1.1\r\n\r\n' +
                    hello('api.anthropic.com')).read
                with self.addresses(), self.upstream(remote):
                    Handler(self.client, None, self.proxy)
                remote.sendall.assert_not_called()
        rows = self.finish()
        self.assertEqual(sum(r['event'] == 'connect_error' for r in rows), 2)
        self.assertEqual(sum(r['event'] == 'transport_error' for r in rows), 2)
        self.assertTrue(rows[-1]['ok'])

    def test_internal_error_fails(self):
        self.proxy.handle_error(None, None)
        rows = self.finish()
        self.assertEqual(rows[-2]['event'], 'internal_error')
        self.assertFalse(rows[-1]['ok'])

    def test_shutdown_incomplete_fails(self):
        worker = Mock()
        worker.is_alive.return_value = True
        self.proxy.workers.add(worker)
        rows = self.finish()
        self.assertEqual(rows[-2]['event'], 'shutdown_incomplete')
        self.assertFalse(rows[-1]['ok'])

    def test_unbound_resolver_peer_fails_before_data(self):
        remote = Mock()
        remote.getpeername.return_value = ('1.1.1.1', 443)
        remote.recv.return_value = b''
        with self.addresses(), self.upstream(remote), \
                patch('isolation_proxy.select.select', return_value=([remote], [], [])):
            Handler(self.client, None, self.proxy)
        rows = self.finish()
        self.assertFalse(rows[-1]['ok'])
        remote.sendall.assert_not_called()
        self.assertFalse(any(r.get('decision') == 'allow' for r in rows))

    def test_connection_with_data_but_unlogged_decision_fails(self):
        remote = Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        original = self.proxy.event
        def event(kind, **values):
            if kind == 'connect':
                raise OSError('decision log write failed')
            original(kind, **values)
        with self.addresses(), self.upstream(remote), patch.object(self.proxy, 'event', side_effect=event):
            Handler(self.client, None, self.proxy)
        rows = self.finish()
        self.assertFalse(rows[-1]['ok'])
        # ClientHello data is available, but must never reach upstream without
        # the durable allow decision. The incomplete proof must still fail.
        remote.sendall.assert_not_called()
        self.assertFalse(any(r.get('decision') == 'allow' for r in rows))

    def test_logged_connection_transport_error_completes_ok(self):
        remote = Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        remote.sendall.side_effect = TimeoutError()
        with self.addresses(), self.upstream(remote):
            Handler(self.client, None, self.proxy)
        rows = self.finish()
        self.assertEqual(rows[-3]['decision'], 'allow')
        self.assertEqual(rows[-2]['event'], 'transport_error')
        self.assertTrue(rows[-1]['ok'])


class ProxyAuditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)
        (self.root / 'config.json').write_text(json.dumps(self.config))
        (self.root / 'trace.1').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 +++ exited with 0 +++\n')
        (self.root / 'commands.json').write_text(json.dumps(dict(
            version=1, agent_failed=False, commands=[dict(exit_code=0, status='completed')])))

    def certify(self, middle=()):
        rows = [dict(event='start'), *middle, dict(event='complete', ok=True)]
        for seq, row in enumerate(rows, 1):
            row.update(seq=seq, run_id='dns', config_hash=digest(self.config))
        return rows

    def audit(self, rows):
        (self.root / 'proxy.jsonl').write_text(''.join(json.dumps(r) + '\n' for r in rows))
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, 'dns', 'prove', 0, complete)
        return verify(self.root)

    def test_refused_resolver_and_transport_events_are_valid_evidence(self):
        self.audit(self.certify([
            dict(event='resolver_incomplete', host='api.anthropic.com', reason='TimeoutError'),
            dict(event='transport_error', host='api.anthropic.com', decision='error', reason='OSError')]))

    def test_evidence_gap_events_fail_even_with_ok_complete(self):
        for event in ('internal_error', 'shutdown_incomplete'):
            with self.subTest(event=event), self.assertRaisesRegex(ValueError, 'proxy log'):
                self.audit(self.certify([dict(event=event)]))

    def test_connection_without_decision_fails(self):
        with self.assertRaisesRegex(ValueError, 'proxy log'):
            self.audit(self.certify([dict(event='connect', host='api.anthropic.com',
                                         port=443, ip='8.8.8.8')]))

    def test_start_complete_sequence_and_binding_still_required(self):
        for field, value in (('seq', 7), ('run_id', 'other'), ('config_hash', 'other')):
            rows = self.certify()
            rows[-1][field] = value
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'proxy log'):
                self.audit(rows)
        for mutation in ('missing_start', 'missing_complete', 'failed_complete', 'duplicate_start', 'early_complete'):
            rows = self.certify()
            if mutation == 'missing_start': rows = rows[1:]
            elif mutation == 'missing_complete': rows = rows[:-1]
            elif mutation == 'failed_complete': rows[-1]['ok'] = False
            else: rows = self.certify([dict(event='start' if mutation == 'duplicate_start' else 'complete', ok=True)])
            with self.subTest(mutation=mutation), self.assertRaisesRegex(ValueError, 'proxy log'):
                self.audit(rows)


if __name__ == '__main__':
    unittest.main()
