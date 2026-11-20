"""Accounting and fail-closed report checks for the isolation proxy."""
import json
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import socket
import socketserver
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events, seal
from isolation_policy import digest
from isolation_proxy import Handler, Proxy
from sup.tests.test_isolation import fixture_config, hello

ROOT = Path(__file__).resolve().parents[2]
RUN = '20261120T023421Z-0123456789ab'


class NetworkMeterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)
        self.config['run_id'] = RUN
        self.config['invocation_sha256'] = 'a' * 64
        (self.root / 'config.json').write_text(json.dumps(self.config))
        (self.root / 'trace.1').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 +++ exited with 0 +++\n')
        (self.root / 'commands.json').write_text(json.dumps(dict(
            version=1, agent_failed=False,
            commands=[dict(exit_code=0, status='completed')])))
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=17, bytes_received=29))

    def write_log(self, terminal, raw_terminal=None):
        rows = [dict(event='start'), terminal]
        for seq, row in enumerate(rows, 1):
            row.update(seq=seq)
            row.setdefault('run_id', RUN)
            row.setdefault('config_hash', digest(self.config))
        text = json.dumps(rows[0]) + '\n'
        text += (raw_terminal if raw_terminal is not None else json.dumps(rows[1])) + '\n'
        (self.root / 'proxy.jsonl').write_text(text)
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, RUN, 'prove', 0, complete)

    def cli(self):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1',
                   PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.run([sys.executable, '-B', '-m', 'sup.ci.network_meter', str(self.root)],
                              cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
        return proc, json.loads(proc.stdout)

    def reseal(self):
        seal(self.root, self.config, RUN, 'prove', 0, True)

    def test_cli_reports_exact_directional_counts_and_total(self):
        proc, result = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((result['bytes_sent'], result['bytes_received'], result['total_bytes']),
                         (17, 29, 46))
        self.assertEqual(result['status'], 'measured')

    def test_proxy_counts_successful_tunnel_sends_and_failed_hello_is_unavailable(self):
        client = Mock()
        client.recv.side_effect = io.BytesIO(
            b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n' + hello('api.github.com')).read
        remote = Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        remote.recv.side_effect = [b'reply', b'']
        with patch.object(socketserver.ThreadingUnixStreamServer, '__init__', return_value=None):
            proxy = Proxy(self.root / 'sock', self.root / 'proxy-test.jsonl', RUN, 'b' * 64,
                          {'api.github.com'})
        try:
            with patch.object(proxy, 'resolve', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
                    patch('isolation_proxy.socket.socket', return_value=remote), \
                    patch('isolation_proxy.select.select', side_effect=[([remote], [], []),
                            ([client], [], []), ([remote], [], [])]):
                client.recv.side_effect = io.BytesIO(
                    b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n' +
                    hello('api.github.com') + b'payload').read
                Handler(client, None, proxy)
            self.assertEqual(proxy.bytes_sent, len(hello('api.github.com')) + len(b'payload'))
            self.assertEqual(proxy.bytes_received, len(b'reply'))
        finally:
            with patch.object(proxy, 'shutdown'), patch.object(proxy, 'server_close'):
                proxy.stop()
            proxy.file.close()

        client = Mock()
        client.recv.side_effect = io.BytesIO(
            b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n' + hello('api.github.com')).read
        remote = Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        remote.sendall.side_effect = OSError('send failed')
        with patch.object(socketserver.ThreadingUnixStreamServer, '__init__', return_value=None):
            proxy = Proxy(self.root / 'sock2', self.root / 'proxy-fail.jsonl', RUN, 'b' * 64,
                          {'api.github.com'})
        try:
            with patch.object(proxy, 'resolve', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
                    patch('isolation_proxy.socket.socket', return_value=remote):
                Handler(client, None, proxy)
            with patch.object(proxy, 'shutdown'), patch.object(proxy, 'server_close'):
                proxy.stop()
            terminal = json.loads((self.root / 'proxy-fail.jsonl').read_text().splitlines()[-1])
            self.assertEqual(terminal['network_status'], 'unavailable')
            self.assertIsNone(terminal['bytes_sent'])
        finally:
            proxy.file.close()

    def test_invalid_and_legacy_counters_are_unavailable(self):
        for value in (-1, True, 2**63):
            with self.subTest(value=value):
                self.write_log(dict(event='complete', ok=True, network_status='measured',
                                    bytes_sent=value, bytes_received=1))
                proc, result = self.cli()
                self.assertEqual(proc.returncode, 1)
                self.assertIsNone(result['total_bytes'])
        for terminal in (
            dict(event='complete', ok=True),
            dict(event='complete', ok=True, network_status='future', bytes_sent=0, bytes_received=0),
        ):
            self.write_log(terminal)
            _, result = self.cli()
            self.assertEqual(result['status'], 'unavailable')
            self.assertIsNone(result['total_bytes'])

    def test_duplicate_counter_keys_and_identity_mismatch_refuse(self):
        terminal = dict(event='complete', ok=True, network_status='measured',
                        bytes_sent=1, bytes_received=2)
        duplicate = json.dumps(terminal).replace('"bytes_sent": 1', '"bytes_sent": 1, "bytes_sent": 1')
        self.write_log(terminal, duplicate)
        _, result = self.cli()
        self.assertEqual(result['status'], 'unavailable')
        terminal['run_id'] = '20261120T023421Z-ffffffffffff'
        self.write_log(terminal)
        _, result = self.cli()
        self.assertEqual(result['status'], 'unavailable')

    def test_report_is_bounded_and_reasons_are_closed(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent='x' * 10000, bytes_received=0))
        proc, result = self.cli()
        self.assertLessEqual(len(proc.stdout.encode()), 2048)
        self.assertIn(result['reason'], {'audit_invalid', 'invalid_counter',
                                         'counter_unavailable', 'invalid_terminal_record',
                                         'unsupported_mode'})


if __name__ == '__main__':
    unittest.main()
