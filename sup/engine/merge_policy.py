"""Fail-closed merge settings, flag and decision policy for the tooling pilot.

Protected paths are limited to .github/, profiles/, merge_policy.py and
pilot_profile.py. Other sup/engine files rely on the required PR reviews.
"""
# LIBRARY_ADMISSION: profile settings | repo:sup/engine/pilot_profile.py#load | load(name) |
#   pilot_profile.py#load, checked 2026-12-01 | sup/engine/merge_policy.py
# LIBRARY_ADMISSION: sibling spec | importlib.util | spec_from_file_location |
#   Python 3.12 importlib.util docs, checked 2026-12-01 | sup/engine/merge_policy.py
# LIBRARY_ADMISSION: sibling module | importlib.util | module_from_spec |
#   Python 3.12 importlib.util docs, checked 2026-12-01 | sup/engine/merge_policy.py
# LIBRARY_ADMISSION: facts shape | jsonschema@4.10.3 | Draft202012Validator |
#   jsonschema 4.10.3 validate docs, checked 2026-12-01 | sup/engine/merge_policy.py
# LIBRARY_ADMISSION: flag kind | os, stat | os.lstat, stat.S_ISREG |
#   Python 3.12 os/stat docs, checked 2026-12-01 | sup/engine/merge_policy.py
# LIBRARY_ADMISSION: setting grammar | re | re.fullmatch |
#   Python 3.12 re docs, checked 2026-12-01 | sup/engine/merge_policy.py
import importlib.util
import os
import re
import stat
from pathlib import Path

from jsonschema import Draft202012Validator

SAFE_MERGE_BY = 'owner'
SAFE_REQUIRED = 2
FLAG_NAME = 'merge-by-pilot.on'
PROTECTED_PREFIXES = (
    '.github/',
    'profiles/',
    'sup/engine/merge_policy.py',
    'sup/engine/pilot_profile.py',
)
# Other sup/engine files are intentionally covered by required reviews.
BLOCKING_LABELS = ('pilot:needs-fix', 'pilot:failed')

_SHA_SCHEMA = {'type': 'string', 'pattern': '^[0-9a-f]{40}$', 'maxLength': 40}
FACTS_SCHEMA = {
    '$schema': 'https://json-schema.org/draft/2020-12/schema',
    'type': 'object',
    'additionalProperties': False,
    'required': [
        'pr', 'state', 'draft', 'base_ref', 'same_repo', 'head', 'head_now',
        'base_sha', 'base_sha_now', 'changed_files', 'labels', 'stop',
        'pilot_gate', 'checks_green', 'threads_unresolved', 'caps', 'claude', 'codex',
    ],
    'properties': {
        'pr': {'type': 'integer', 'minimum': 1},
        'state': {'type': 'string'},
        'draft': {'type': 'boolean'},
        'base_ref': {'type': 'string'},
        'same_repo': {'type': 'boolean'},
        'head': _SHA_SCHEMA,
        'head_now': _SHA_SCHEMA,
        'base_sha': _SHA_SCHEMA,
        'base_sha_now': _SHA_SCHEMA,
        'changed_files': {'type': 'array', 'items': {'type': 'string'}},
        'labels': {'type': 'array', 'items': {'type': 'string'}},
        'stop': {'type': 'boolean'},
        'pilot_gate': {'type': 'string'},
        'checks_green': {'type': 'boolean'},
        'threads_unresolved': {'type': ['integer', 'null'], 'minimum': 0},
        'caps': {'type': 'string'},
        'claude': {'enum': ['pass', 'changes', 'none']},
        'codex': {'enum': ['clean', 'findings', 'none']},
    },
}
_VALIDATOR = Draft202012Validator(FACTS_SCHEMA)


def _load_profile_module():
    path = Path(__file__).with_name('pilot_profile.py')
    spec = importlib.util.spec_from_file_location('merge_policy_pilot_profile', path)
    if spec is None or spec.loader is None:
        raise ImportError('pilot profile loader unavailable')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_PROFILE = _load_profile_module()


def read_settings(name=None):
    """Read both settings afresh, falling back independently to safe values."""
    try:
        values = _PROFILE.load(name)
    except (ValueError, OSError):
        return SAFE_MERGE_BY, SAFE_REQUIRED
    merge_by = values.get('PILOT_MERGE_BY', '')
    required = values.get('PILOT_REQUIRED_REVIEWS', '')
    if re.fullmatch(r'(owner|pilot)', merge_by) is None:
        merge_by = SAFE_MERGE_BY
    if re.fullmatch(r'[012]', required) is None:
        required = str(SAFE_REQUIRED)
    return merge_by, int(required)


def flag_enabled(state):
    """Return true only for a regular, non-symlink policy flag file."""
    if not isinstance(state, (str, os.PathLike)) or not state:
        return False
    try:
        mode = os.lstat(os.path.join(state, FLAG_NAME)).st_mode
    except (OSError, TypeError, ValueError):
        return False
    return stat.S_ISREG(mode)


def merge_policy(facts, settings, enabled):
    """Return the first fail-closed merge decision for a single facts record."""
    if enabled is not True:
        return 'owner', 'pilot merging is off'
    if (not isinstance(settings, tuple) or len(settings) != 2
            or settings[0] != 'pilot'):
        return 'owner', 'merge_by is owner'
    required = settings[1]
    if type(required) is not int or required not in (0, 1, 2):
        required = SAFE_REQUIRED
    if not _VALIDATOR.is_valid(facts):
        return 'wait', 'merge facts invalid'
    if facts['stop']:
        return 'wait', 'STOP file present'
    if facts['state'] != 'open':
        return 'wait', 'pull request is not open'
    if facts['draft']:
        return 'wait', 'pull request is a draft'
    if facts['base_ref'] != 'main':
        return 'wait', 'base is not main'
    if not facts['same_repo']:
        return 'wait', 'head repository is not this repository'
    if facts['head'] != facts['head_now']:
        return 'wait', 'head moved since the evidence was read'
    if facts['base_sha'] != facts['base_sha_now']:
        return 'wait', 'base moved since the evidence was read'
    protected = sorted(path for path in facts['changed_files']
                       if any(path.startswith(prefix) for prefix in PROTECTED_PREFIXES))
    if protected:
        return 'owner', f'protected path changed: {protected[0]}'
    blocking = sorted(set(facts['labels']) & set(BLOCKING_LABELS))
    if blocking:
        return 'wait', f'blocking label present: {blocking[0]}'
    if facts['caps'] != 'ok':
        return 'wait', 'size or format caps not verified'
    if facts['pilot_gate'] != 'success':
        return 'wait', 'hosted qualification not green on this head'
    if not facts['checks_green']:
        return 'wait', 'required checks not green'
    threads = facts['threads_unresolved']
    if threads is None:
        return 'wait', 'review threads unreadable'
    if threads > 0:
        return 'wait', f'{threads} unresolved review threads'
    if facts['claude'] == 'changes':
        return 'wait', 'claude review changes'
    if facts['codex'] == 'findings':
        return 'wait', 'codex review findings'
    if required >= 1 and facts['claude'] != 'pass':
        return 'wait', 'claude review none'
    if required >= 2 and facts['codex'] != 'clean':
        return 'wait', 'codex review none'
    return 'merge', 'all gates hold'
