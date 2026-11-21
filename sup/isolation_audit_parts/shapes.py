"""Fail-closed shape checks for sealed isolation audit evidence."""
import json


def loads_json(data, expected_root=None, message=''):
    try:
        value = json.loads(data)
    except RecursionError as error:
        raise ValueError('JSON evidence nesting limit exceeded') from error
    if expected_root is not None and not isinstance(value, expected_root):
        raise ValueError(message)
    return value


def load_json(path, expected_root, message, reader):
    return loads_json(reader(path).decode(), expected_root, message)


def config(config, require_cwd=True, require_policy=True):
    if require_policy or 'skeleton_dirs' in config:
        if not isinstance(config.get('skeleton_dirs'), list) or any(not isinstance(x, str) for x in config['skeleton_dirs']):
            raise ValueError('invalid sandbox configuration mounts')
    if require_policy or 'mounts' in config:
        mounts = config.get('mounts')
        if not isinstance(mounts, list):
            raise ValueError('invalid sandbox configuration mounts')
        for mount in mounts:
            if not isinstance(mount, dict) or not isinstance(mount.get('target'), str) or not isinstance(mount.get('kind'), str):
                raise ValueError('invalid sandbox configuration mounts')
            if (mount['kind'] in ('bind', 'ro-bind') and not isinstance(mount.get('source'), str)) or ('source' in mount and not isinstance(mount['source'], str)):
                raise ValueError('invalid sandbox configuration mounts')
    if require_policy or 'login' in config:
        if not isinstance(config.get('login'), list) or any(not isinstance(x, str) for x in config['login']):
            raise ValueError('invalid sandbox configuration login')
    if ((require_cwd and not isinstance(config.get('cwd'), str)) or
            ('cwd' in config and not isinstance(config['cwd'], str)) or
            ('trace_initial_cwd' in config and not isinstance(config['trace_initial_cwd'], str))):
        raise ValueError('invalid sandbox configuration cwd')
    objects = config.get('executable_objects')
    if 'executable_objects' in config:
        if not isinstance(objects, dict) or any(not isinstance(row, dict) or not isinstance(row.get('path'), str) for row in objects.values()):
            raise ValueError('invalid executable object configuration')
    capability = config.get('database_capability')
    if 'database_capability' in config:
        if not isinstance(capability, dict) or not isinstance(capability.get('mounts'), list) or any(
                not isinstance(row, dict) or not isinstance(row.get('target'), str)
                for row in capability['mounts']):
            raise ValueError('invalid database capability configuration')


def receipt_shape(receipt):
    required = ('launcher_complete', 'exit_code', 'mode', 'config_hash', 'run_id', 'files')
    if any(key not in receipt for key in required):
        raise ValueError('invalid receipt evidence: missing required field')
    if (type(receipt['launcher_complete']) is not bool or type(receipt['exit_code']) is not int or
            not isinstance(receipt['mode'], str) or not isinstance(receipt['config_hash'], str) or
            not isinstance(receipt['run_id'], str) or not isinstance(receipt['files'], dict) or
            any(not isinstance(k, str) or not isinstance(v, str) or len(v) != 64 or
                any(c not in '0123456789abcdef' for c in v) for k, v in receipt['files'].items())):
        raise ValueError('invalid receipt evidence')


def proxy_row(row):
    if any(key not in row for key in ('event', 'seq', 'run_id', 'config_hash')):
        raise ValueError('invalid proxy evidence: missing required field')
