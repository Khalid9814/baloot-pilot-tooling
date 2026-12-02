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


def excerpt(data, limit=LIMIT):
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else str(data)
    for pattern in _secret_formats().values():
        text = re.sub(pattern, '[redacted]', text)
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


def read_tail(path):
    flags = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return b''
            source.seek(0, os.SEEK_END)
            size = source.tell()
            source.seek(max(0, size - READ_LIMIT))
            return source.read(READ_LIMIT)
    except OSError:
        return b''


def report_cause(data):
    if data and data.strip():
        print('cause: ' + excerpt(data), file=sys.stderr)


def main(args):
    if args == ['-']:
        data = sys.stdin.buffer.read(READ_LIMIT)
    else:
        data = b'\n'.join(read_tail(path) for path in args)
    print(excerpt(data))
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
