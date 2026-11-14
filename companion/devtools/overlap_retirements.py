"""Strict, machine-local retirement records; proposals are never active input."""
import json
from datetime import datetime, timezone


AUDIT_TEXT = {'type': 'string', 'minLength': 1, 'pattern': r'\S',
              'not': {'pattern': r'[\x00-\x1f\x7f]'}}
EVIDENCE = {
    'type': 'array', 'minItems': 1, 'uniqueItems': True,
    'items': {'type': 'string', 'not': {'pattern': r'\s'}, 'pattern':
              r'^https://github\.com/Khalid9814/baloot-platform/'
              r'(pull/[1-9][0-9]*|commit/[0-9a-f]{40}|'
              r'issues/(929|1527)#issuecomment-[1-9][0-9]*)$'},
}
ENTRY = {
    'type': 'object', 'additionalProperties': False,
    'required': ['task', 'reason', 'evidence', 'retired_by', 'retired_at'],
    'properties': {'task': AUDIT_TEXT, 'reason': AUDIT_TEXT, 'evidence': EVIDENCE,
                   'retired_by': AUDIT_TEXT, 'retired_at': {
                       'type': 'string', 'maxLength': 20,
                       'pattern': r'^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$'}},
}
SCHEMA = {
    'type': 'object',
    'propertyNames': {'pattern': r'^[1-9][0-9]*$', 'not': {'pattern': r'\s'}},
    'additionalProperties': ENTRY,
}
RELEASE_SCHEMA = {
    'type': 'object', 'propertyNames': SCHEMA['propertyNames'],
    'additionalProperties': {
        'type': 'object', 'additionalProperties': False,
        'required': ['kind', 'id', 'paths', 'reason', 'evidence', 'retired_by', 'retired_at'],
        'properties': {
            **{key: value for key, value in ENTRY['properties'].items() if key != 'task'},
            'kind': {'const': 'released_paths'},
            'id': {'type': 'string', **SCHEMA['propertyNames']},
            'paths': {'type': 'array', 'minItems': 1, 'uniqueItems': True,
                      'items': {'type': 'string'}},
        },
    },
}


def unique_object(pairs):
    # json owns decoding; reject duplicate audit fields before dict conversion.
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate retirement ledger key')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('non-JSON retirement ledger constant')


def audit_time(value):
    return datetime.fromisoformat(value)


def load_retirements(path, schema=SCHEMA, audit_field='retired_at'):
    try:
        from jsonschema import Draft202012Validator, ValidationError
    except ImportError as exc:
        raise ValueError('retirement ledger schema validator unavailable') from exc
    entries = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique_object,
                         parse_constant=reject_constant)
    try:
        Draft202012Validator(schema).validate(entries)
    except ValidationError as exc:
        raise ValueError('malformed retirement ledger') from exc
    for entry in entries.values():
        if audit_time(entry[audit_field]) > datetime.now(timezone.utc):
            raise ValueError('retirement timestamp is in the future')
    return entries


def load_releases(path, exact_path):
    entries = load_retirements(path, RELEASE_SCHEMA)
    for identifier, entry in entries.items():
        if identifier != entry['id']:
            raise ValueError('release id disagrees with ledger key')
        for value in entry['paths']:
            exact_path(value)  # Reuse the checker's exact repository-path policy.
    return entries


def check_claim_time(comment, entry, audit_field='retired_at'):
    changed = audit_time(comment.get('updated_at', comment['created_at']))
    if changed.tzinfo is None or changed >= audit_time(entry[audit_field]):
        raise ValueError('claim edited after retirement; re-audit required')


def retirement_notice(comment, entry):
    check_claim_time(comment, entry)
    return f"RETIRED {comment['id']} {entry['reason']}"
