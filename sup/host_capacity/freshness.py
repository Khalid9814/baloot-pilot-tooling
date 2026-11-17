"""Read and report freshness of host capacity observations."""

import json
from pathlib import Path


HOSTS = ('khalidWorks', 'sknana')


def read_capacity(state_dir, host, *, now_ns, max_age_s=900):
    """Return the validated capacity observation and its freshness status."""
    if host not in HOSTS:
        raise ValueError('unknown host')
    if type(max_age_s) is not int or max_age_s <= 0:
        raise ValueError('max_age_s must be a positive int')

    result = {
        'host': host,
        'status': None,
        'age_s': None,
        'load': None,
        'governor': None,
    }
    directory = Path(state_dir) / 'host-capacity'
    if directory.is_symlink():
        result['status'] = 'symlink'
        return result
    if not directory.exists():
        result['status'] = 'missing'
        return result

    path = directory / (host + '.json')
    if path.is_symlink():
        result['status'] = 'symlink'
        return result
    if not path.exists():
        result['status'] = 'missing'
        return result

    try:
        with path.open(encoding='utf-8') as stream:
            value = json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError):
        result['status'] = 'invalid'
        return result

    if (not isinstance(value, dict) or value.get('host') != host or
            type(value.get('observed_ns')) is not int or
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
