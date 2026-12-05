"""Project profile loader for the shared pilot engine.

PURPOSE   Read one project profile (profiles/<name>.env) without executing it.
INPUTS    PILOT_PROFILE (default: baloot-platform); PILOT_PROFILE_DIR (default:
          <repo>/profiles). Profile files hold plain KEY=VALUE lines.
OUTPUTS   load() returns a dict of the required keys. As a script: prints
          KEY=VALUE lines for `sup/engine/pilot-profile.sh`; exit 2 on any invalid profile.
INVARIANTS The default profile reproduces the constants hard-coded before
          profiles existed, so callers that adopt it keep their behaviour.
          Values are never expanded or evaluated.
"""
import os
import re
import sys
from pathlib import Path, PurePosixPath

DEFAULT = 'baloot-platform'
REQUIRED = ('PILOT_PROFILE_NAME', 'PILOT_PRODUCT_REPO', 'PILOT_PRODUCT_DIR',
            'PILOT_HOME', 'PILOT_STATE_DIR', 'PILOT_LOG_FILE')
_NAME = re.compile(r'[a-z0-9][a-z0-9-]{0,63}')
_KEY = re.compile(r'PILOT_[A-Z0-9_]{1,60}')
_VALUE = re.compile(r'[A-Za-z0-9_./@:+-]{1,240}')
_REPO = re.compile(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+')
_OWNER_CHANNEL = re.compile(r'[A-Za-z0-9_-]{1,64}')
_BOT_TOKEN = re.compile(r'[0-9]+:[A-Za-z0-9_-]{20,}')
OPTIONAL = ('PILOT_OWNER_CHANNEL', 'PILOT_REQUIRE_REQUIRED_LIBRARIES',
            'PILOT_REQUIRE_NAMED_TESTS', 'PILOT_MERGE_BY',
            'PILOT_REQUIRED_REVIEWS', 'PILOT_TASKS_DIR', 'PILOT_CODE_ROOT',
            'PILOT_HOST_CENTRAL', 'PILOT_HOST_WORKER')
_ALLOWED = set(REQUIRED + OPTIONAL)
DEFAULTS = {
    'PILOT_TASKS_DIR': '/home/khalid/work/codex-tasks',
    'PILOT_CODE_ROOT': '/home/khalid/work/baloot-autopilot3',
    'PILOT_HOST_CENTRAL': 'khalidWorks',
    'PILOT_HOST_WORKER': 'sknana',
}
_HOST_NAME = re.compile(r'[A-Za-z][A-Za-z0-9-]{0,62}')


class ProfileError(ValueError):
    pass


def profile_dir():
    configured = os.environ.get('PILOT_PROFILE_DIR')
    return Path(configured) if configured else Path(__file__).resolve().parents[2] / 'profiles'


def parse(text, name):
    values = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        key, sep, value = line.partition('=')
        if (not sep or not _KEY.fullmatch(key) or key not in _ALLOWED
                or (not _VALUE.fullmatch(value) and not (key == 'PILOT_OWNER_CHANNEL' and not value))):
            raise ProfileError(f'{name}:{number}: expected PILOT_KEY=plain-value')
        if any(part in key for part in ('TOKEN', 'SECRET', 'KEY', 'PASSWORD')):
            raise ProfileError(f'{name}:{number}: sensitive profile key refused')
        if _BOT_TOKEN.fullmatch(value):
            raise ProfileError(f'{name}:{number}: bot token-shaped value refused')
        if key in values:
            raise ProfileError(f'{name}:{number}: duplicate {key}')
        values[key] = value
    missing = [key for key in REQUIRED if key not in values]
    if missing:
        raise ProfileError(f'{name}: missing {", ".join(missing)}')
    if values['PILOT_PROFILE_NAME'] != name:
        raise ProfileError(f'{name}: PILOT_PROFILE_NAME does not match file name')
    if not _REPO.fullmatch(values['PILOT_PRODUCT_REPO']):
        raise ProfileError(f'{name}: PILOT_PRODUCT_REPO must be owner/repo')
    for key in REQUIRED[2:]:
        if not values[key].startswith('/'):
            raise ProfileError(f'{name}: {key} must be an absolute path')
    channel = values.get('PILOT_OWNER_CHANNEL', '')
    if channel and not _OWNER_CHANNEL.fullmatch(channel):
        raise ProfileError(f'{name}: invalid PILOT_OWNER_CHANNEL')
    if ('PILOT_REQUIRE_REQUIRED_LIBRARIES' in values
            and values['PILOT_REQUIRE_REQUIRED_LIBRARIES'] != '1'):
        raise ProfileError(f'{name}: PILOT_REQUIRE_REQUIRED_LIBRARIES must be 1')
    if ('PILOT_REQUIRE_NAMED_TESTS' in values
            and re.fullmatch(r'[01]', values['PILOT_REQUIRE_NAMED_TESTS']) is None):
        raise ProfileError(f'{name}: PILOT_REQUIRE_NAMED_TESTS must be 0 or 1')
    path_keys = ('PILOT_TASKS_DIR', 'PILOT_CODE_ROOT')
    for key in path_keys:
        if key not in values:
            continue
        value = values[key]
        path = PurePosixPath(value)
        if (not path.is_absolute() or str(path) != value or value.startswith('//')
                or value == '/' or '..' in path.parts):
            raise ProfileError(f'{name}: {key} must be a canonical absolute path')
    host_keys = ('PILOT_HOST_CENTRAL', 'PILOT_HOST_WORKER')
    for key in host_keys:
        if key in values and _HOST_NAME.fullmatch(values[key]) is None:
            raise ProfileError(f'{name}: {key} must be a host name')
    central = values.get('PILOT_HOST_CENTRAL', DEFAULTS['PILOT_HOST_CENTRAL'])
    worker = values.get('PILOT_HOST_WORKER', DEFAULTS['PILOT_HOST_WORKER'])
    if central == worker:
        raise ProfileError(f'{name}: PILOT_HOST_CENTRAL and PILOT_HOST_WORKER must differ')
    values['PILOT_OWNER_CHANNEL'] = channel
    return values


def load(name=None):
    name = name or os.environ.get('PILOT_PROFILE') or DEFAULT
    if not _NAME.fullmatch(name):
        raise ProfileError(f'invalid profile name: {name!r}')
    path = profile_dir() / (name + '.env')
    if path.is_symlink() or not path.is_file():
        raise ProfileError(f'profile not found: {path}')
    return parse(path.read_text(encoding='utf-8'), name)


def get(key, name=None):
    if key not in DEFAULTS:
        raise ProfileError(f'unknown profile key: {key}')
    values = load(name)
    value = values.get(key, DEFAULTS[key])
    if key in ('PILOT_TASKS_DIR', 'PILOT_CODE_ROOT'):
        return Path(value)
    return value


def main(argv):
    try:
        values = load(argv[1] if len(argv) > 1 else None)
    except ProfileError as error:
        print(f'profile: {error}', file=sys.stderr)
        return 2
    for key in sorted(values):
        print(f'{key}={values[key]}')
    if 'PILOT_REQUIRE_NAMED_TESTS' not in values:
        print('PILOT_REQUIRE_NAMED_TESTS=0')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
