"""Pure validation for typed incident disposition records."""

import re
from collections.abc import Mapping


SCHEMA = 'disposition/v1'
FIELDS = frozenset({
    'schema', 'incident_id', 'resolution_id', 'tooling_generation',
    'next_state', 'completion',
})
_SHA256 = re.compile(r'[0-9a-f]{64}')
_IDENTITIES = ('incident_id', 'resolution_id', 'tooling_generation')
_EXPECTED = ('incident_id', 'resolution_id', 'tooling_generation', 'next_state')


def validate_disposition(record, *, incident_id=None, resolution_id=None,
                         tooling_generation=None, next_state=None):
    """Validate a complete record against explicit caller supplied custody."""
    expected = {
        'incident_id': incident_id,
        'resolution_id': resolution_id,
        'tooling_generation': tooling_generation,
        'next_state': next_state,
    }
    for name in _EXPECTED:
        value = expected[name]
        if not isinstance(value, str) or not value:
            raise ValueError(f'expected {name} custody is required')

    if not isinstance(record, Mapping) or set(record) != FIELDS:
        raise ValueError('disposition record must have the exact schema fields')
    if any(not isinstance(value, str) for value in record.values()):
        raise ValueError('disposition record fields must be strings')
    if record['schema'] != SCHEMA:
        raise ValueError('unsupported disposition schema')
    for name in _IDENTITIES:
        if _SHA256.fullmatch(record[name]) is None:
            raise ValueError(f'{name} must be lowercase SHA-256 hex')
    if not record['next_state']:
        raise ValueError('next_state must be non-empty')
    if record['completion'] != 'completed':
        raise ValueError('disposition completion must be completed')
    for name in _EXPECTED:
        if record[name] != expected[name]:
            raise ValueError(f'disposition {name} custody mismatch')
    return dict(record)
