"""Accounting and fail-closed report checks for the isolation proxy."""
import json
import errno
import io
import os
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ci.network_meter as meter
from isolation_audit import access_events, seal, verify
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
        text += raw_terminal if raw_terminal is not None else json.dumps(rows[1])
        (self.root / 'proxy.jsonl').write_text(text + '\n')
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, RUN, 'prove', 0, complete)
    def cli(self):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='1',
                   PYTHONDONTWRITEBYTECODE='1')
        proc = subprocess.run([sys.executable, '-B', '-m', 'sup.ci.network_meter', str(self.root)],
                              cwd=ROOT, env=env, text=True, capture_output=True, timeout=30)
        return proc, json.loads(proc.stdout)
    def reseal_log(self, rows):
        (self.root / 'proxy.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, RUN, 'prove', 0, complete)
    def test_cli_reports_exact_counts(self):
        proc, result = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((result['bytes_sent'], result['bytes_received'], result['total_bytes']),
                         (17, 29, 46))
        self.assertEqual(result['status'], 'measured')
    def test_non_object_identity_and_deep_json_are_json_unavailable(self):
        receipt_path, config_path = self.root / 'receipt.json', self.root / 'config.json'
        receipt_raw, config_raw = receipt_path.read_bytes(), config_path.read_bytes()
        cases = [('receipt.json', 'null'), ('config.json', '[]')]
        for shape in ('list', 'values'):
            bad = json.loads(receipt_raw)
            bad['files'] = list(bad['files']) if shape == 'list' else {key: [] for key in bad['files']}
            cases.append(('receipt.json', json.dumps(bad)))
        for name, value in cases:
            with self.subTest(name=name):
                receipt_path.write_bytes(receipt_raw); config_path.write_bytes(config_raw)
                (self.root / name).write_text(value)
                if name == 'receipt.json' and value != 'null':
                    self.assertEqual(meter._identity(self.root)[1], 'audit_invalid')
                result = meter.report(self.root)
                self.assertEqual((result['status'], result['reason']), ('unavailable', 'audit_invalid'))
                self.assertIsNone(result['total_bytes'])
        (self.root / 'config.json').write_text(json.dumps(self.config))
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        (self.root / 'proxy.jsonl').write_text('[' * 1100 + '0' + ']' * 1100 + '\n')
        proc = subprocess.run([sys.executable, '-B', '-m', 'sup.ci.network_meter', str(self.root)],
                              cwd=ROOT, text=True, capture_output=True, timeout=30)
        self.assertEqual(json.loads(proc.stdout)['status'], 'unavailable')
    def test_bounded_single_descriptor_read_rejects_special_and_oversize(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        self.assertEqual(verify(self.root, require_enforce=False)['mode'], 'prove')
        real_open = os.open
        with patch.object(meter.os, 'open', wraps=real_open) as opened:
            meter.report(self.root)
            self.assertEqual(sum(call.args[0] == self.root / 'proxy.jsonl'
                                 for call in opened.call_args_list), 1)
        (self.root / 'proxy.jsonl').unlink()
        os.mkfifo(self.root / 'proxy.jsonl')
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            self.assertEqual(meter.report(self.root)['status'], 'unavailable')
        (self.root / 'proxy.jsonl').unlink()
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        (self.root / 'proxy.jsonl').write_text('x' * (meter.MAX_PROXY_LOG + 1))
        self.assertEqual(meter.report(self.root)['status'], 'unavailable')
        self.assertLessEqual(len(json.dumps(meter.report(self.root)).encode()), 2048)
    def test_binding_and_single_terminal_checks_are_isolated(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        self.assertEqual(verify(self.root, require_enforce=False)['mode'], 'prove')
        rows = [dict(seq=1, event='start', run_id=RUN, config_hash=digest(self.config)),
                dict(seq=2, event='complete', ok=True, network_status='measured',
                     bytes_sent=1, bytes_received=2, run_id='20261120T023421Z-ffffffffffff',
                     config_hash=digest(self.config))]
        # Bypass audit's overlapping checks to isolate each meter binding guard.
        for key, bad in (('run_id', '20261120T023421Z-ffffffffffff'),
                         ('config_hash', 'c' * 64)):
            rows[-1]['run_id'], rows[-1]['config_hash'] = RUN, digest(self.config)
            rows[-1][key] = bad
            self.reseal_log(rows)
            with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
                self.assertEqual(meter.report(self.root)['status'], 'unavailable')
        rows[-1].update(run_id=RUN, config_hash=digest(self.config))
        rows.append(dict(rows[-1]))
        rows[-1]['seq'] = 3
        self.reseal_log(rows)
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            result = meter.report(self.root)
        self.assertEqual(result.get('reason'), 'invalid_terminal_record')
    def test_sealed_evidence_is_verified_before_reporting(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=3, bytes_received=4))
        (self.root / 'proxy.jsonl').write_text((self.root / 'proxy.jsonl').read_text().replace('"bytes_sent": 3', '"bytes_sent": 8'))
        self.assertEqual(meter.report(self.root)['status'], 'unavailable')
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            self.assertEqual(meter.report(self.root)['status'], 'measured')
    def test_duplicate_key_hook_and_closed_reason_set(self):
        terminal = dict(seq=2, event='complete', ok=True, network_status='measured',
                        bytes_sent=1, bytes_received=2, run_id=RUN,
                        config_hash=digest(self.config))
        duplicate = json.dumps(terminal).replace('"bytes_sent": 1',
                                                '"bytes_sent": 1, "bytes_sent": 1')
        start = dict(seq=1, event='start', run_id=RUN, config_hash=digest(self.config))
        (self.root / 'proxy.jsonl').write_text(json.dumps(start) + '\n' + duplicate + '\n')
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            result = meter.report(self.root)
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'duplicate_key'))
        self.assertEqual(meter._unavailable({}, 'arbitrary').get('reason'), 'audit_invalid')
    def test_invalid_and_legacy_counters_are_unavailable(self):
        cases = ((-1, 0, 'invalid_counter'), (True, 0, 'invalid_counter'),
                 (0, -1, 'invalid_counter'), (0, True, 'invalid_counter'),
                 (meter.MAX_NETWORK_BYTES + 1, 0, 'invalid_counter'),
                 (0, meter.MAX_NETWORK_BYTES + 1, 'invalid_counter'),
                 (meter.MAX_NETWORK_BYTES, 1, 'invalid_counter'),
                 (None, None, 'invalid_counter'))
        for sent, received, reason in cases:
            with self.subTest(sent=sent, received=received):
                terminal = dict(event='complete', ok=True, network_status='measured')
                if sent is not None:
                    terminal.update(bytes_sent=sent, bytes_received=received)
                self.write_log(terminal)
                with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
                    result = meter.report(self.root)
                self.assertIsNone(result['total_bytes'])
                self.assertEqual((result['status'], result['reason']), ('unavailable', reason))
    def test_unsupported_network_status_is_counter_unavailable(self):
        self.write_log(dict(event='complete', ok=True, network_status='not_measured',
                            bytes_sent=4, bytes_received=5))
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            result = meter.report(self.root)
        self.assertIsNone(result['total_bytes'])
        self.assertEqual((result['status'], result['reason']),
                         ('unavailable', 'counter_unavailable'))
    def test_post_read_cap_rejects_valid_padded_json(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        log = self.root / 'proxy.jsonl'; raw = log.read_bytes()
        log.write_bytes(raw[:raw.rfind(b'}')] + b' ' * (meter.MAX_PROXY_LOG + 1 - len(raw)) +
                        raw[raw.rfind(b'}'):])
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}), \
                patch.object(meter.json, 'loads', wraps=json.loads) as loads:
            result = meter.report(self.root)
            self.assertEqual(loads.call_count, 2, 'over-cap input must refuse before proxy JSON parsing')
        self.assertIsNone(result['total_bytes']); self.assertEqual((result['status'], result['reason']), ('unavailable', 'audit_invalid'))
    def test_nonregular_proxy_log_reason_and_nofollow_symlink(self):
        self.write_log(dict(event='complete', ok=True, network_status='measured',
                            bytes_sent=1, bytes_received=2))
        log = self.root / 'proxy.jsonl'
        real_fstat = os.fstat
        def directory_for_proxy(fd):
            actual = real_fstat(fd)
            if os.readlink('/proc/self/fd/' + str(fd)) == str(log):
                return Mock(st_mode=0o040755)
            return actual
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}), \
                patch.object(meter.os, 'fstat', side_effect=directory_for_proxy):
            result = meter.report(self.root)
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'audit_invalid'))
        valid_log = log.read_bytes(); log.unlink()
        target = self.root / 'sealed-log.jsonl'
        target.write_bytes(valid_log); log.symlink_to(target)
        with patch.object(meter, 'verify', return_value={'mode': 'prove'}):
            result = meter.report(self.root)
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'audit_invalid'))
    def test_identity_reader_bounds_and_rejects_symlink_and_nonregular(self):
        self.assertGreaterEqual(meter.MAX_IDENTITY_FILE, 86761)
        self.assertLess((self.root / 'receipt.json').stat().st_size, meter.MAX_IDENTITY_FILE); self.assertLess((self.root / 'config.json').stat().st_size, meter.MAX_IDENTITY_FILE)
        receipt = self.root / 'receipt.json'
        original = receipt.read_bytes()
        receipt.write_bytes(original + b' ' * (meter.MAX_IDENTITY_FILE + 1 - len(original)))
        self.assertEqual(meter._identity(self.root)[1], 'audit_invalid')
        receipt.unlink(); target = self.root / 'receipt-target.json'
        target.write_bytes(original)
        receipt.symlink_to(target)
        self.assertEqual(meter._identity(self.root)[1], 'audit_invalid')
        receipt.unlink()
        receipt.mkdir()
        self.assertEqual(meter._identity(self.root)[1], 'audit_invalid')
        with self.assertRaisesRegex(ValueError, 'not a regular file'):
            meter._read_regular(receipt, meter.MAX_IDENTITY_FILE)
    def test_deep_identity_and_report_recursion_are_unavailable(self):
        (self.root / 'receipt.json').write_text('[' * 1100 + '0' + ']' * 1100)
        self.assertEqual(meter.report(self.root)['reason'], 'audit_invalid')
        with patch.object(meter, '_report', side_effect=RecursionError()):
            result = meter.report(self.root)
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'audit_invalid'))
    def test_unsupported_mode_is_refused_with_specific_reason(self):
        with patch.object(meter, 'verify', return_value={'mode': 'shadow'}):
            result = meter.report(self.root)
        self.assertIsNone(result['total_bytes'])
        self.assertEqual((result['status'], result['reason']), ('unavailable', 'unsupported_mode'))
    def test_report_is_bounded_even_for_untrusted_large_identity(self):
        with patch.object(meter, '_identity', return_value=({'unexpected': 'x' * 3000}, None)), \
                patch.object(meter, 'verify', return_value={'mode': 'shadow'}):
            result = meter.report(self.root)
        self.assertLessEqual(len(json.dumps(result, separators=(',', ':')).encode()), meter.MAX_REPORT)
        self.assertEqual(result['reason'], 'audit_invalid')
    def _proxy(self, suffix):
        with patch.object(socketserver.ThreadingUnixStreamServer, '__init__', return_value=None):
            proxy = Proxy(self.root / ('sock-' + suffix), self.root / ('proxy-' + suffix),
                          RUN, 'b' * 64, {'api.github.com'})
        return proxy
    def _handler(self, proxy, client, remote=None, select_side=None):
        client.recv.side_effect = io.BytesIO(
            b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n' + hello('api.github.com') + b'payload').read
        with patch.object(proxy, 'resolve', return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
                patch('isolation_proxy.public_addresses', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
                patch('isolation_proxy.socket.socket', return_value=remote or Mock()), \
                patch('isolation_proxy.select.select', side_effect=select_side or [([remote], [], []), ([], [], [])]):
            (remote or Mock()).getpeername.return_value = ('8.8.8.8', 443)
            Handler(client, None, proxy)
    def _stop(self, proxy):
        with patch.object(proxy, 'shutdown'), patch.object(proxy, 'server_close'):
            proxy.stop()
    def test_handler_send_failures_counter_overflow_and_success_stop_counts(self):
        tunnel = hello('api.github.com')
        # A relay-direction send fails after the handshake was successfully counted.
        proxy, client, remote = self._proxy('relay-fail'), Mock(), Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        remote.recv.return_value = b'reply'
        remote.sendall.side_effect = [None, OSError('relay failed')]
        self._handler(proxy, client, remote, [([client], [], [])])
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-relay-fail').read_text().splitlines()[-1])
        self.assertEqual(row['network_status'], 'unavailable')
        self.assertFalse(proxy.network_available)
        self.assertEqual(row['event'], 'complete')
        # A failed CONNECT 200 response is unavailable even though no tunnel began.
        proxy, client = self._proxy('connect-fail'), Mock()
        client.recv.side_effect = io.BytesIO(b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n').read
        client.sendall.side_effect = [OSError('connect response failed'), None]
        with patch.object(proxy, 'resolve', return_value=[(2, 1, 6, '', ('8.8.8.8', 443))]), \
                patch('isolation_proxy.public_addresses', return_value=[(2, 1, 6, '', ('8.8.8.8', 443))]):
            Handler(client, None, proxy)
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-connect-fail').read_text().splitlines()[-1])
        self.assertEqual(row['network_status'], 'unavailable')
        self.assertFalse(proxy.network_available)
        self.assertEqual(row['event'], 'complete')
        # ClientHello forwarding fails after CONNECT succeeded; the final record is unavailable.
        proxy, client, remote = self._proxy('hello-send-fail'), Mock(), Mock()
        remote.getpeername.return_value = ('8.8.8.8', 443)
        remote.sendall.side_effect = OSError('hello send failed')
        self._handler(proxy, client, remote)
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-hello-send-fail').read_text().splitlines()[-1])
        self.assertFalse(proxy.network_available)
        self.assertEqual((row['event'], row['network_status']), ('complete', 'unavailable'))
        # A failed 403 is also a network-send failure, reached through Handler.
        proxy, client = self._proxy('forbidden-send-fail'), Mock()
        client.recv.side_effect = io.BytesIO(
            b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n' + hello('other.example')).read
        client.sendall.side_effect = [None, OSError('403 send failed')]
        with patch.object(proxy, 'resolve', return_value=[
                (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]), \
                patch('isolation_proxy.public_addresses', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]):
            Handler(client, None, proxy)
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-forbidden-send-fail').read_text().splitlines()[-1])
        self.assertFalse(proxy.network_available)
        self.assertEqual((row['event'], row['network_status']), ('complete', 'unavailable'))
        # Overflow refuses the counter instead of wrapping it.
        proxy, client, remote = self._proxy('overflow'), Mock(), Mock()
        proxy.bytes_sent = 2**63 - 1
        remote.getpeername.return_value = ('8.8.8.8', 443)
        self._handler(proxy, client, remote, [([client], [], []), ([client], [], [])])
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-overflow').read_text().splitlines()[-1])
        self.assertEqual((row['network_status'], row['bytes_sent']), ('unavailable', None))
        proxy = self._proxy('shutdown-incomplete')
        worker = Mock()
        worker.is_alive.return_value = True
        proxy.workers.add(worker)
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-shutdown-incomplete').read_text().splitlines()[-1])
        self.assertEqual((row['network_status'], row['bytes_received']), ('unavailable', None))
        # Successful stop seals exact directional counts.
        proxy = self._proxy('success-stop')
        proxy.bytes_sent, proxy.bytes_received = len(tunnel), 6
        self._stop(proxy)
        row = json.loads((self.root / 'proxy-success-stop').read_text().splitlines()[-1])
        self.assertEqual((row['network_status'], row['bytes_sent'], row['bytes_received']),
                         ('measured', len(tunnel), 6))
    def test_real_unix_proxy_loopback_and_meter_cli_end_to_end(self):
        sock_tmp = tempfile.TemporaryDirectory(); self.addCleanup(sock_tmp.cleanup); sock_path = Path(sock_tmp.name) / 'proxy.sock'
        try:
            listener = socket.socket()
        except OSError as error:
            if error.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT,
                               errno.EPROTONOSUPPORT, errno.EOPNOTSUPP):
                self.skipTest('host denies TCP socket creation: ' + str(error))
            raise
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        request, response = hello('api.github.com'), b'upstream-reply'
        observed = []
        def upstream():
            conn, _ = listener.accept()
            with conn:
                observed.append(conn.recv(65536))
                conn.sendall(response)
            listener.close()
        thread = threading.Thread(target=upstream)
        thread.daemon = True
        thread.start()
        (self.root / 'proxy.jsonl').unlink()
        try:
            proxy = Proxy(sock_path, self.root / 'proxy.jsonl', RUN, digest(self.config), {'api.github.com'})
        except OSError as error:
            listener.close()
            if error.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT,
                               errno.EPROTONOSUPPORT, errno.EOPNOTSUPP):
                self.skipTest('host denies Unix socket bind: ' + str(error))
            raise
        server_thread = threading.Thread(target=proxy.serve_forever, daemon=True)
        server_thread.start()
        try:
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(5)
            try:
                client.connect(str(sock_path))
            except OSError:
                raise
            with patch('isolation_proxy.public_addresses', return_value=[
                    (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('127.0.0.1', port))]):
                client.sendall(b'CONNECT api.github.com:443 HTTP/1.1\r\n\r\n')
                self.assertIn(b'200', client.recv(4096))
                client.sendall(request)
                data = b''
                while len(data) < len(response):
                    data += client.recv(len(response) - len(data))
                self.assertEqual(data, response, (observed, (self.root / 'proxy.jsonl').read_text()))
            client.close()
        finally:
            proxy.stop()
            server_thread.join(5)
            thread.join(5)
        self.assertEqual(observed, [request])
        terminal = json.loads((self.root / 'proxy.jsonl').read_text().splitlines()[-1])
        self.assertEqual((terminal['bytes_sent'], terminal['bytes_received'], terminal['network_status']),
                         (len(request), len(response), 'measured'))
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text(json.dumps(events))
        seal(self.root, self.config, RUN, 'prove', 0, complete)
        proc, result = self.cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual((result['status'], result['bytes_sent'], result['bytes_received']),
                         ('measured', len(request), len(response)))
if __name__ == '__main__':
    unittest.main()
