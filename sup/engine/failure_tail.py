"""Redacted, bounded excerpts for pilot failure diagnostics."""
import importlib.util
import os
import re
import stat
import sys
from pathlib import Path

LIMIT = 500
READ_LIMIT = 65536
JOINER = ' ... '


def _secret_formats():
    path = Path(__file__).resolve().parents[1] / 'tooling-index.py'
    spec = importlib.util.spec_from_file_location('failure_tail_tooling_index', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SECRET_FORMATS


def _redact_token_remainders(text):
    def redact(match):
        value = match.group(0)
        diversity = max((value.count(char) for char in set(value)), default=0)
        return '[redacted]' if len(set(value)) > 3 and diversity < len(value) // 2 else value

    return re.sub(r'(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])', redact, text)


def _redact_pem_blocks(text):
    pattern = (
        r'-----BEGIN ((?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY)-----\r?\n'
        r'.*?(?:^-----END \1-----|\Z)'
    )
    return re.sub(pattern, '[redacted]', text, flags=re.MULTILINE | re.DOTALL)


def _redact_leading_pem_remainder(data):
    pattern = (
        rb'\A(?P<body>(?:[A-Za-z0-9+/=]{1,128}(?:\r?\n|\Z)|\r?\n)+)?'
        rb'(?P<end>-----END (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----)?'
    )
    match = re.match(pattern, data)
    if match is None or (match.group('body') is None and match.group('end') is None):
        return data
    body = match.group('body') or b''
    has_long_line = any(len(line) >= 16 for line in body.splitlines())
    has_padding = any(line.endswith(b'=') for line in body.splitlines())
    if match.group('end') is None and not has_long_line:
        if match.end() != len(data) or not has_padding:
            return data
    if match.group('end') is None:
        return b''
    return data[match.end():]


def _drop_partial_line(data, leading):
    marker = b'\n'
    boundary = data.find(marker) if leading else data.rfind(marker)
    if boundary < 0:
        return b''
    if leading:
        return data[boundary + 1:]
    return data[:boundary + 1]


def excerpt(data, limit=LIMIT):
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else str(data)
    for pattern in _secret_formats().values():
        text = re.sub(pattern, '[redacted]', text)
    text = _redact_pem_blocks(text)
    text = _redact_token_remainders(text)
    text = ''.join(char if char.isprintable() or char == '\u200b' else ' ' for char in text)
    text = ' '.join(text.split()).replace('`', "'")
    text = re.sub(r'(?<!\w)@(\w)', lambda match: '@\u200b' + match.group(1), text)
    if not text:
        return '(no output)'
    if len(text) > limit:
        head = min(125, limit - len(JOINER))
        tail = limit - head - len(JOINER)
        text = text[:head] + JOINER + text[-tail:]
    return text


def read_tail(path, drop_partial=False):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return b''
            source.seek(0, os.SEEK_END)
            size = source.tell()
            source.seek(max(0, size - READ_LIMIT))
            data = source.read(READ_LIMIT)
            if drop_partial and size > READ_LIMIT:
                data = _drop_partial_line(data, leading=True)
                return _redact_leading_pem_remainder(data)
            return data
    except OSError:
        return b''


def report_cause(data):
    if data and data.strip():
        print('cause: ' + excerpt(data), file=sys.stderr)


def main(args):
    if args == ['-']:
        data = sys.stdin.buffer.read(READ_LIMIT)
        if len(data) == READ_LIMIT:
            data = _drop_partial_line(data, leading=False)
    else:
        data = b'\n'.join(read_tail(path, drop_partial=True) for path in args)
    print(excerpt(data))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
