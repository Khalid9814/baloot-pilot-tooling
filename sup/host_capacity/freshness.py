"""Read and report freshness of host capacity observations."""

import errno
import json
import os
import stat
from pathlib import Path


HOSTS = ('khalidWorks', 'sknana')
MAX_RECORD_BYTES = 65536



def _open_status(error, path):
    if error.errno == errno.ENOENT:
        return 'missing'
    # O_NOFOLLOW reports a final symlink as ELOOP, or as ENOTDIR together with
    # O_DIRECTORY; ENOTDIR from a regular file or any other error is invalid.
    if error.errno == errno.ELOOP:
        return 'symlink'
    if error.errno == errno.ENOTDIR and os.path.islink(path):
        return 'symlink'
    return 'invalid'


def read_capacity(state_dir, host, *, now_ns, max_age_s=900):
    """Return the validated capacity observation and its freshness status."""
    if host not in HOSTS:
        raise ValueError('unknown host')
    if type(max_age_s) is not int or max_age_s <= 0:
        raise ValueError('max_age_s must be a positive int')
    # A float (NaN, inf) or unbounded clock would make every comparison
    # false or overflow, so a stale record could read as fresh.
    if type(now_ns) is not int or not 0 <= now_ns < 2 ** 63:
        raise ValueError('now_ns must be an int in the 64-bit nanosecond range')

    result = {
        'host': host,
        'status': None,
        'age_s': None,
        'load': None,
        'governor': None,
    }
    # Pin the capacity directory, then open the record relative to it: neither
    # a symlink swapped in after a check nor a FIFO can redirect or block the
    # read. Only a small regular file is read.
    directory = Path(state_dir) / 'host-capacity'
    try:
        os.fspath(directory).encode('utf-8')
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except (ValueError, UnicodeError):
        result['status'] = 'invalid'
        return result
    except OSError as error:
        result['status'] = _open_status(error, directory)
        return result
    try:
        fd = os.open(host + '.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dir_fd)
    except OSError as error:
        result['status'] = _open_status(error, directory / (host + '.json'))
        return result
    finally:
        os.close(dir_fd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_RECORD_BYTES:
            result['status'] = 'invalid'
            return result
        raw = os.read(fd, MAX_RECORD_BYTES + 1)
    except OSError:
        result['status'] = 'invalid'
        return result
    finally:
        os.close(fd)
    try:
        if len(raw) > MAX_RECORD_BYTES:
            raise ValueError('record too large')
        value = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError):
        # Covers bad UTF-8, bad JSON and over-long integers.
        result['status'] = 'invalid'
        return result

    if (not isinstance(value, dict) or value.get('host') != host or
            type(value.get('observed_ns')) is not int or
            not 0 <= value['observed_ns'] < 2 ** 63 or
            any(value.get(key) is not None and not isinstance(value[key], str)
                for key in ('load', 'governor'))):
        result['status'] = 'invalid'
        return result

    observed_ns = value['observed_ns']
    age_s = (now_ns - observed_ns) / 1_000_000_000
    result.update(age_s=age_s, load=value.get('load'), governor=value.get('governor'))
    if age_s < -60:
        result['status'] = 'invalid'
    elif age_s > max_age_s:
        result['status'] = 'stale'
    else:
        result['status'] = 'ok'
    return result


def alerts(state_dir, *, now_ns, max_age_s=900, hosts=HOSTS):
    """Return warning and critical alerts for non-fresh host observations."""
    result = {}
    for host in hosts:
        observation = read_capacity(
            state_dir, host, now_ns=now_ns, max_age_s=max_age_s)
        status = observation['status']
        if status == 'ok':
            continue
        severity = 'WARN' if status in ('stale', 'missing') else 'CRIT'
        message = f"Host {host} capacity is {status}"
        age_s = observation['age_s']
        if age_s is not None:
            message += f" (age {int(age_s)} seconds)"
        result[f'host-capacity-{host}'] = (severity, message)
    return result
