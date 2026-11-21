"""Small CONNECT-only filtering proxy; no TLS plaintext or request credentials logged."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import ipaddress
import json
import os
import re
import select
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time

DNS_TIMEOUT = 3
SHUTDOWN_TIMEOUT = 2
MAX_NETWORK_BYTES = 2**63 - 1
DNS_COMMAND = 'import json,socket,sys; print(json.dumps(socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)))'


class PolicyDenied(ValueError):
    """A parsed request violated a network policy, rather than framing."""


def authority(value, hosts):
    match = re.fullmatch(r'([A-Za-z0-9.-]+):443', value)
    if not match or match[1].lower() not in hosts:
        raise PolicyDenied('destination outside exact HTTPS allowlist')
    return match[1].lower()


def public_addresses(host, resolver=None):
    # Pure address policy is also used by tests. Real proxy handlers always
    # inject Proxy.resolve, so NSS never runs in a host handler thread.
    addresses = (resolver or socket.getaddrinfo)(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        raise PolicyDenied('non-public DNS answer')
    return addresses


def receive(sock, size):
    result = b''
    while len(result) < size:
        block = sock.recv(size - len(result))
        if not block:
            raise ValueError('truncated TLS ClientHello')
        result += block
    return result


def client_hello(sock):
    """Admitted RFC 8446/6066 subset; unsupported framing fails closed.

    Exception and non-author decision: codex-tasks/sol-libadmit.md.
    """
    header = receive(sock, 5)
    length = int.from_bytes(header[3:5], 'big')
    if header[0] != 22 or header[1:3] not in (b'\x03\x01', b'\x03\x02', b'\x03\x03') or not 40 <= length <= 16384:
        raise ValueError('TLS ClientHello required')
    body = receive(sock, length)
    if body[0] != 1 or int.from_bytes(body[1:4], 'big') != len(body) - 4:
        raise ValueError('fragmented or invalid ClientHello')
    pos = 4
    def take(size):
        nonlocal pos
        if size < 0 or pos + size > len(body):
            raise ValueError('truncated TLS vector')
        data = body[pos:pos+size]; pos += size
        return data
    def vector(width):
        return take(int.from_bytes(take(width), 'big'))
    if take(2) != b'\x03\x03':
        raise ValueError('unsupported ClientHello legacy version')
    take(32)
    if len(vector(1)) > 32:
        raise ValueError('oversized TLS session id')
    ciphers = vector(2)
    if not ciphers or len(ciphers) % 2 or vector(1) != b'\x00':
        raise ValueError('invalid TLS cipher/compression vectors')
    extensions = vector(2)
    if pos != len(body):
        raise ValueError('trailing ClientHello data')
    seen, name, offset = set(), None, 0
    while offset < len(extensions):
        if offset + 4 > len(extensions):
            raise ValueError('truncated TLS extension header')
        kind, size = struct.unpack('!HH', extensions[offset:offset+4]); offset += 4
        if kind in seen or offset + size > len(extensions):
            raise ValueError('duplicate or truncated TLS extension')
        seen.add(kind)
        value = extensions[offset:offset+size]; offset += size
        if kind == 0xfe0d:
            raise ValueError('encrypted ClientHello not inspectable')
        if kind == 0:
            # Exactly one host_name entry; its two nested length vectors must
            # consume the complete extension, including the server-name list.
            if len(value) < 6 or int.from_bytes(value[:2], 'big') != len(value)-2 or value[2] != 0 or int.from_bytes(value[3:5], 'big') != len(value)-5:
                raise ValueError('invalid TLS server-name list')
            name = value[5:].decode('ascii').lower()
            labels = name.split('.')
            if len(name) > 253 or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels):
                raise ValueError('invalid TLS host name')
    if name is None:
        raise ValueError('TLS server name required')
    return header + body, name


class Proxy(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    block_on_close = False

    def __init__(self, path, logfile, run_id, config_hash, hosts):
        self.file = open(logfile, 'x', buffering=1)
        self.run_id, self.config_hash, self.hosts = run_id, config_hash, hosts
        self.lock, self.active, self.failed, self.sequence = threading.Lock(), set(), False, 0
        self.bytes_sent, self.bytes_received = 0, 0
        self.network_available = True
        self.stopping, self.workers, self.sealed = threading.Event(), set(), False
        try:
            super().__init__(str(path), Handler)
            self.event('start')
        except BaseException:
            self.file.close()
            raise

    def event(self, event, **values):
        with self.lock:
            if self.sealed:
                return  # shutdown already sealed incomplete evidence
            self.sequence += 1
            self.file.write(json.dumps(dict(seq=self.sequence, time=time.time(), run_id=self.run_id,
                                           config_hash=self.config_hash, event=event, **values)) + '\n')
            self.file.flush()
            os.fsync(self.file.fileno())

    def handle_error(self, request, address):
        self.failed = True
        self.event('internal_error')

    def add_network_bytes(self, direction, amount):
        with self.lock:
            field = 'bytes_sent' if direction == 'sent' else 'bytes_received'
            value = getattr(self, field) + amount
            if value > MAX_NETWORK_BYTES:
                self.network_available = False
                return
            setattr(self, field, value)

    def process_request(self, request, address):
        # Track workers before starting them, avoiding an accept/stop race.
        with self.lock:
            if self.stopping.is_set():
                self.shutdown_request(request)
                return
            worker = threading.Thread(target=self.process_request_thread, args=(request, address), daemon=True)
            self.workers.add(worker)
            try:
                worker.start()
            except BaseException:
                self.workers.discard(worker)
                raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            with self.lock:
                self.workers.discard(threading.current_thread())

    def resolve(self, host, port, **kwargs):
        child = None
        deadline = time.monotonic() + DNS_TIMEOUT
        try:
            if self.stopping.is_set():
                raise TimeoutError('resolver cancelled')
            child = subprocess.Popen([sys.executable, '-c', DNS_COMMAND, host],
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            while True:
                remaining = deadline - time.monotonic()
                if self.stopping.is_set() or remaining <= 0:
                    raise TimeoutError('resolver cancelled or timed out')
                try:
                    output, _ = child.communicate(timeout=min(.05, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            if child.returncode:
                raise OSError('resolver failed')
            return [(family, kind, proto, canon, tuple(address))
                    for family, kind, proto, canon, address in json.loads(output)]
        except (OSError, ValueError, TypeError, subprocess.SubprocessError) as error:
            # Resolution precedes every upstream socket. Failure refuses this
            # request without sending bytes; it is not an evidence gap.
            self.event('resolver_incomplete', host=host, reason=type(error).__name__)
            raise OSError('incomplete DNS resolution') from error
        finally:
            if child is not None:
                if child.poll() is None:
                    child.kill()
                child.communicate(timeout=1)  # reap the owned resolver, never a host NSS thread

    def stop(self):
        deadline = time.monotonic() + SHUTDOWN_TIMEOUT
        self.stopping.set()
        self.shutdown()
        with self.lock:
            active = list(self.active)
            workers = list(self.workers)
        for sock in active:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()  # also interrupts a socket not yet connected
        self.server_close()
        for worker in workers:
            worker.join(max(0, deadline - time.monotonic()))
        pending = sum(worker.is_alive() for worker in workers)
        if pending:
            self.failed = True
            self.network_available = False
            self.event('shutdown_incomplete', workers=pending)
        self.event('complete', ok=not self.failed,
                   bytes_sent=self.bytes_sent if self.network_available else None,
                   bytes_received=self.bytes_received if self.network_available else None,
                   network_status='measured' if self.network_available else 'unavailable')
        with self.lock:
            self.sealed = True
            self.file.close()


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client, server = self.request, self.server
        remote = None
        with server.lock:
            server.active.add(client)
        host = None
        try:
            if getattr(server, 'stopping', None) is not None and server.stopping.is_set():
                raise OSError('proxy stopping')
            client.settimeout(20)
            request = b''
            while not request.endswith(b'\r\n\r\n'):
                if len(request) >= 8192:
                    raise ValueError('oversized proxy headers')
                request += receive(client, 1)
            # Never retain or emit headers (including Proxy-Authorization).
            first = request.split(b'\r\n', 1)[0].decode('ascii').split(' ')
            if len(first) != 3 or first[0] != 'CONNECT' or first[2] != 'HTTP/1.1':
                raise ValueError('only HTTPS CONNECT is supported')
            host = authority(first[1], server.hosts)
            addresses = public_addresses(host, resolver=getattr(server, 'resolve', None))
            try:
                client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            except OSError:
                server.network_available = False
                raise
            hello, name = client_hello(client)
            if name != host:
                raise PolicyDenied('TLS SNI differs from CONNECT destination')
            # Connect to the validated numeric address: no second DNS lookup/rebinding.
            for family, kind, proto, _, address in addresses:
                try:
                    remote = socket.socket(family, kind, proto)
                    with server.lock:
                        if getattr(server, 'stopping', None) is not None and server.stopping.is_set():
                            raise OSError('proxy stopping')
                        server.active.add(remote)  # shutdown also interrupts connect()
                    remote.settimeout(20)
                    server.event('connect_attempt', host=host, port=443, ip=address[0])
                    remote.connect(address)
                    break
                except OSError as error:
                    server.event('connect_error', host=host, port=443, ip=address[0], reason=type(error).__name__)
                    if remote:
                        with server.lock:
                            server.active.discard(remote)
                        remote.close()
                    remote = None
                    if getattr(server, 'stopping', None) is not None and server.stopping.is_set():
                        raise OSError('proxy stopping')
            if remote is None:
                raise OSError('all validated addresses failed')
            with server.lock:
                server.active.add(remote)
            try:
                peer = remote.getpeername()
                if (ipaddress.ip_address(peer[0]) != ipaddress.ip_address(address[0]) or
                        peer[1] != address[1]):
                    raise ValueError('upstream peer differs from validated DNS endpoint')
                server.event('connect', host=host, port=443, ip=peer[0], decision='allow')
            except (OSError, ValueError, TypeError, IndexError):
                # An established socket must be bound to validated DNS and a
                # durable allow decision before even ClientHello is forwarded.
                server.failed = True
                raise
            try:
                remote.sendall(hello)
            except OSError:
                server.network_available = False
                raise
            server.add_network_bytes('sent', len(hello))
            while True:
                ready, _, _ = select.select([client, remote], [], [], 60)
                if not ready:
                    raise TimeoutError('idle tunnel')
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        server.event('disconnect', host=host)
                        return
                    destination = remote if source is client else client
                    try:
                        destination.sendall(data)
                    except OSError:
                        server.network_available = False
                        raise
                    server.add_network_bytes('sent' if source is client else 'received', len(data))
        except (ValueError, OSError, UnicodeError, IndexError, struct.error) as error:
            # Log just the authority when syntactically safe; never arbitrary request bytes.
            if host is None and 'first' in locals() and len(first) == 3:
                match = re.fullmatch(r'([A-Za-z0-9.-]{1,253}):[0-9]{1,5}', first[1])
                host = match[1].lower() if match else None
            event = ('deny' if isinstance(error, PolicyDenied) else
                     'parse_error' if isinstance(error, (ValueError, UnicodeError, IndexError, struct.error)) else
                     'transport_error')
            server.event(event, host=host, reason=type(error).__name__, decision='deny' if event=='deny' else 'error')
            try:
                client.sendall(b'HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n')
            except OSError:
                server.network_available = False
        finally:
            with server.lock:
                server.active.discard(client)
                server.active.discard(remote)
            if remote:
                remote.close()
