"""Load the selected project's checked-in pilot profile."""
import os
import re
from pathlib import Path


def load():
    name = os.environ.get('PILOT_PROFILE', 'baloot-platform')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', name):
        raise ValueError(f'Invalid PILOT_PROFILE: {name!r}')
    path = Path(__file__).resolve().parents[2] / 'profiles' / f'{name}.env'
    if not path.is_file():
        raise ValueError(f'Unknown PILOT_PROFILE {name!r}: {path}')
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        key, separator, value = line.partition('=')
        if not separator or not key.strip() or not value.strip():
            raise ValueError(f'Invalid profile entry in {path}: {line!r}')
        values[key.strip()] = value.strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',
                        values.get('PILOT_PRODUCT_REPO', '')):
        raise ValueError(f'Invalid or missing PILOT_PRODUCT_REPO in {path}')
    return values
