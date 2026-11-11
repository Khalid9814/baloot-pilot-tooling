"""Small CONNECT-only filtering proxy; no TLS plaintext or request credentials logged."""
import ipaddress
import json
import os
import re
import select
import socket
import socketserver
import struct
import threading
import time


class PolicyDenied(ValueError):
    """A parsed request violated a network policy, rather than framing."""


def authority(value, hosts):
    match = re.fullmatch(r'([A-Za-z0-9.-]+):443', value)
    if not match or match[1].lower() not in hosts:
        raise PolicyDenied('destination outside exact HTTPS allowlist')
    return match[1].lower()


def public_addresses(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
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
    daemon_threads = False
    block_on_close = True

    def __init__(self, path, logfile, run_id, config_hash, hosts):
        self.file = open(logfile, 'x', buffering=1)
        self.run_id, self.config_hash, self.hosts = run_id, config_hash, hosts
        self.lock, self.active, self.failed, self.sequence = threading.Lock(), set(), False, 0
        try:
            super().__init__(str(path), Handler)
            self.event('start')
        except BaseException:
            self.file.close()
            raise

    def event(self, event, **values):
        with self.lock:
            self.sequence += 1
            self.file.write(json.dumps(dict(seq=self.sequence, time=time.time(), run_id=self.run_id,
                                           config_hash=self.config_hash, event=event, **values)) + '\n')
            self.file.flush()
            os.fsync(self.file.fileno())

    def handle_error(self, request, address):
        self.failed = True
        self.event('internal_error')

    def stop(self):
        self.shutdown()
        with self.lock:
            active = list(self.active)
        for sock in active:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.server_close()
        self.event('complete', ok=not self.failed)
        self.file.close()


class Handler(socketserver.BaseRequestHandler):
    def handle(self):
        client, server = self.request, self.server
        remote = None
        with server.lock:
            server.active.add(client)
        host = None
        try:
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
            addresses = public_addresses(host)
            client.sendall(b'HTTP/1.1 200 Connection Established\r\n\r\n')
            hello, name = client_hello(client)
            if name != host:
                raise PolicyDenied('TLS SNI differs from CONNECT destination')
            # Connect to the validated numeric address: no second DNS lookup/rebinding.
            for family, kind, proto, _, address in addresses:
                try:
                    remote = socket.socket(family, kind, proto)
                    remote.settimeout(20)
                    server.event('connect_attempt', host=host, port=443, ip=address[0])
                    remote.connect(address)
                    break
                except OSError as error:
                    server.event('connect_error', host=host, port=443, ip=address[0], reason=type(error).__name__)
                    if remote:
                        remote.close()
                    remote = None
            if remote is None:
                raise OSError('all validated addresses failed')
            with server.lock:
                server.active.add(remote)
            server.event('connect', host=host, port=443, ip=remote.getpeername()[0], decision='allow')
            remote.sendall(hello)
            while True:
                ready, _, _ = select.select([client, remote], [], [], 60)
                if not ready:
                    raise TimeoutError('idle tunnel')
                for source in ready:
                    data = source.recv(65536)
                    if not data:
                        server.event('disconnect', host=host)
                        return
                    (remote if source is client else client).sendall(data)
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
                pass
        finally:
            with server.lock:
                server.active.discard(client)
                server.active.discard(remote)
            if remote:
                remote.close()
