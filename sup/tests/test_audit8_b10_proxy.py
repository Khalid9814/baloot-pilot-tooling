"""F216: hung NSS resolution cannot keep the launcher in cleanup."""
import io
import json
from pathlib import Path
import socket
import socketserver
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolation_proxy as proxy


class ProxyShutdown(unittest.TestCase):
    def resolver_fixture(self):
        server = proxy.Proxy.__new__(proxy.Proxy)
        server.stopping = threading.Event()
        server.failed = False
        server.event = Mock()
        return server

    def test_dns_deadline_kills_and_reaps_child_without_shutdown(self):
        server = self.resolver_fixture()
        children = []
        real_popen = subprocess.Popen
        def child(*args, **kwargs):
            process = real_popen([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)
            children.append(process)
            return process
        with patch.object(proxy, 'DNS_TIMEOUT', .1), patch('subprocess.Popen', side_effect=child):
            began = time.monotonic()
            with self.assertRaises(OSError):
                server.resolve('github.com', 443)
            self.assertLess(time.monotonic()-began, 1.5)
        self.assertFalse(server.failed)  # No upstream socket exists on DNS failure.
        self.assertTrue(all(p.poll() is not None for p in children))
        self.assertEqual(server.event.call_args.args[0], 'resolver_incomplete')

    def test_resolved_numeric_addresses_still_receive_public_address_validation(self):
        server = self.resolver_fixture()
        for address in ('8.8.8.8', '127.0.0.1'):
            result = json.dumps([[socket.AF_INET, socket.SOCK_STREAM, 6, '', [address, 443]]])
            command = 'print('+repr(result)+')'
            with self.subTest(address=address), patch.object(proxy, 'DNS_COMMAND', command):
                if address == '127.0.0.1':
                    with self.assertRaises(proxy.PolicyDenied):
                        proxy.public_addresses('github.com', resolver=server.resolve)
                else:
                    self.assertEqual(proxy.public_addresses('github.com', resolver=server.resolve)[0][4], (address, 443))

    def test_stalled_resolver_is_cancelled_reaped_and_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Exercise the real threading mixin/handler/stop path with an
            # in-memory accepted client; this host forbids binding sockets.
            with patch.object(socketserver.UnixStreamServer, '__init__', return_value=None):
                server = proxy.Proxy(root/'socket', root/'log', 'run', 'hash', {'github.com'})
            server.RequestHandlerClass = proxy.Handler
            server.shutdown = lambda: None
            started = threading.Event()
            children = []
            real_popen = subprocess.Popen

            def slow_child(*args, **kwargs):
                child = real_popen([sys.executable, '-c', 'import time; time.sleep(60)'], **kwargs)
                children.append(child)
                started.set()
                return child

            def old_blocking_dns(*args, **kwargs):
                started.set()
                time.sleep(2)
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))]

            class Client:
                def __init__(self):
                    self.data = io.BytesIO(b'CONNECT github.com:443 HTTP/1.1\r\n\r\n')
                    self.closed = False
                def recv(self, size): return self.data.read(size)
                def settimeout(self, seconds): pass
                def shutdown(self, how): self.closed = True
                def close(self): self.closed = True
                def sendall(self, data):
                    if self.closed: raise OSError('client closed')
            client = Client()
            stopped = False
            try:
                with patch('socket.getaddrinfo', side_effect=old_blocking_dns), \
                     patch('subprocess.Popen', side_effect=slow_child), \
                     patch.object(socketserver.TCPServer, 'server_close', return_value=None):
                    server.process_request(client, None)
                    self.assertTrue(started.wait(3), 'handler did not enter resolver: '+(root/'log').read_text())
                    began = time.monotonic()
                    server.stop()
                    stopped = True
                    self.assertLess(time.monotonic()-began, 1.5)
                    self.assertFalse(server.failed)
                    self.assertTrue(children, 'DNS must execute beyond the host handler thread')
                    self.assertTrue(all(p.poll() is not None for p in children), 'resolver child leaked')
                    self.assertFalse(getattr(server, 'workers', set()), 'proxy handler leaked')
                rows = [json.loads(line) for line in (root/'log').read_text().splitlines()]
                self.assertEqual(rows[-1]['event'], 'complete')
                self.assertIs(rows[-1]['ok'], True)
                self.assertTrue(any(row['event']=='resolver_incomplete' for row in rows))
                self.assertTrue(any(row['event']=='transport_error' and row['decision']=='error' for row in rows))
                self.assertFalse(any(row['event']=='connect' for row in rows))
            finally:
                client.close()
                if not stopped:
                    with patch.object(socketserver.TCPServer, 'server_close', return_value=None):
                        server.stop()
                for child in children:
                    if child.poll() is None:
                        child.kill()
                        child.wait(3)


if __name__ == '__main__':
    unittest.main()
