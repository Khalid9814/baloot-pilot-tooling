"""Report byte counts from sealed isolation proxy evidence."""
import argparse
import json
from pathlib import Path
import re
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from isolation_audit import verify

MAX_NETWORK_BYTES = 2**63 - 1
MAX_PROXY_LOG = 16 * 1024 * 1024
MAX_REPORT = 2048
RUN_ID = re.compile(r'\d{8}T\d{6}Z-[0-9a-f]{12}\Z')
SHA256 = re.compile(r'[0-9a-f]{64}\Z')
REASONS = {'audit_invalid', 'unsupported_mode', 'counter_unavailable',
           'invalid_counter', 'invalid_terminal_record'}


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def _identity(directory):
    result = {}
    try:
        receipt = json.loads((directory / 'receipt.json').read_text())
        config = json.loads((directory / 'config.json').read_text())
        for key, value, pattern in (
            ('run_id', receipt.get('run_id'), RUN_ID),
            ('config_hash', receipt.get('config_hash'), SHA256),
            ('invocation_sha256', config.get('invocation_sha256'), SHA256),
        ):
            if isinstance(value, str) and pattern.fullmatch(value):
                result[key] = value
    except (OSError, ValueError, TypeError):
        pass
    return result


def _unavailable(identity, reason):
    return dict(schema=1, **identity, status='unavailable', total_bytes=None,
                reason=reason if reason in REASONS else 'audit_invalid')


def report(directory):
    directory = Path(directory)
    identity = _identity(directory)
    try:
        receipt = verify(directory, require_enforce=False)
        if receipt.get('mode') not in ('enforce', 'prove'):
            return _unavailable(identity, 'unsupported_mode')
        proxy_path = directory / 'proxy.jsonl'
        if proxy_path.stat().st_size > MAX_PROXY_LOG:
            return _unavailable(identity, 'audit_invalid')
        raw = proxy_path.read_text()
        rows = [json.loads(line, object_pairs_hook=_pairs) for line in raw.splitlines()]
        terminal = [row for row in rows if isinstance(row, dict) and row.get('event') == 'complete']
        if len(terminal) != 1 or terminal[0] is not rows[-1]:
            return _unavailable(identity, 'invalid_terminal_record')
        row = terminal[0]
        if (row.get('run_id') != identity.get('run_id') or
                row.get('config_hash') != identity.get('config_hash')):
            return _unavailable(identity, 'audit_invalid')
        if row.get('network_status') != 'measured':
            return _unavailable(identity, 'counter_unavailable')
        sent, received = row.get('bytes_sent'), row.get('bytes_received')
        if (type(sent) is not int or type(received) is not int or
                sent < 0 or received < 0 or sent > MAX_NETWORK_BYTES or
                received > MAX_NETWORK_BYTES or sent + received > MAX_NETWORK_BYTES):
            return _unavailable(identity, 'invalid_counter')
        result = dict(schema=1, status='measured', **identity, unit='bytes',
                      bytes_sent=sent, bytes_received=received,
                      total_bytes=sent + received)
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        result = _unavailable(identity, 'audit_invalid')
    encoded = json.dumps(result, separators=(',', ':'), sort_keys=True)
    if len(encoded.encode('utf-8')) > MAX_REPORT:
        return _unavailable({}, 'audit_invalid')
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence_dir')
    args = parser.parse_args(argv)
    result = report(Path(args.evidence_dir))
    print(json.dumps(result, separators=(',', ':'), sort_keys=True))
    return 0 if result['status'] == 'measured' else 1


if __name__ == '__main__':
    sys.exit(main())
