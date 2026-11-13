"""Adjudicated exact scopes for active comments with unparseable ownership."""
from overlap_retirements import AUDIT_TEXT, ENTRY, EVIDENCE, RELEASE_SCHEMA, SCHEMA, load_retirements


CLAIM_PATHS_SCHEMA = {
    'type': 'object', 'propertyNames': SCHEMA['propertyNames'],
    'additionalProperties': {
        'type': 'object', 'additionalProperties': False,
        'required': ['kind', 'id', 'paths', 'reason', 'evidence',
                     'adjudicated_by', 'adjudicated_at'],
        'properties': {
            'kind': {'const': 'claim_paths'},
            'id': RELEASE_SCHEMA['additionalProperties']['properties']['id'],
            'paths': RELEASE_SCHEMA['additionalProperties']['properties']['paths'],
            'reason': AUDIT_TEXT, 'evidence': EVIDENCE, 'adjudicated_by': AUDIT_TEXT,
            'adjudicated_at': ENTRY['properties']['retired_at'],
        },
    },
}


def load_claim_paths(path, exact_path, retired, released):
    entries = load_retirements(path, CLAIM_PATHS_SCHEMA, audit_field='adjudicated_at')
    if entries.keys() & retired.keys():
        raise ValueError('claim cannot be both retired and adjudicated active')
    for identifier, entry in entries.items():
        if identifier != entry['id']:
            raise ValueError('claim_paths id disagrees with ledger key')
        for value in entry['paths']:
            exact_path(value)
        if set(entry['paths']) & set(released.get(identifier, {}).get('paths', [])):
            raise ValueError('a path cannot be both claimed and released for the same comment')
    return entries
