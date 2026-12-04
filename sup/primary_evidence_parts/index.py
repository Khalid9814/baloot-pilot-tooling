"""Pure row authority operations for primary evidence indexes."""
import hashlib
import json

import jsonschema

from . import evidence


_ROW_VALIDATOR = jsonschema.Draft202012Validator(evidence.ROW_SCHEMA)
_ROW_FIELDS = frozenset(evidence.ROW_SCHEMA['properties'])


def _validate_row(row):
    if not isinstance(row, dict) or set(row) != _ROW_FIELDS:
        raise ValueError('invalid row')
    try:
        evidence._tokens(row['pr'], row['head'], row['run'])
        _ROW_VALIDATOR.validate(row)
    except (ValueError, jsonschema.ValidationError) as error:
        raise ValueError('invalid row') from error
    return row


def row_key(row):
    """Validate a complete row and return its stable identity tuple."""
    _validate_row(row)
    return row['pr'], row['head'], row['run']


def rows_for_pr(rows, pr):
    """Return validated rows belonging to one exact PR number."""
    if type(pr) is not int or pr <= 0:
        raise ValueError('invalid PR')
    return canonical_rows(row for row in rows if row_key(row)[0] == pr)


def canonical_rows(rows):
    """Return validated rows sorted by PR, head and run."""
    validated = [_validate_row(row) for row in rows]
    return sorted(
        validated,
        key=lambda row: (row['pr'], row['head'], row['run'], _row_order(row)),
    )


def canonical_digest(rows):
    """Hash the canonical UTF-8 JSON projection of rows."""
    raw = json.dumps(
        canonical_rows(rows), sort_keys=True, separators=(',', ':'), ensure_ascii=False
    ).encode('utf-8')
    return hashlib.sha256(raw).hexdigest()


def _row_order(row):
    return json.dumps(row, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def merge_rows(local_rows, incoming_rows):
    """Union rows, retaining divergent same-key rows only in conflicts."""
    acknowledged = {}
    conflicts = {}
    for row in (*canonical_rows(local_rows), *canonical_rows(incoming_rows)):
        key = row['pr'], row['head'], row['run']
        if key in conflicts:
            if row not in conflicts[key]:
                conflicts[key] = sorted((*conflicts[key], row), key=_row_order)
            continue
        existing = acknowledged.get(key)
        if existing is None:
            acknowledged[key] = row
        elif existing != row:
            conflicts[key] = sorted((existing, row), key=_row_order)
            del acknowledged[key]
    merged = sorted(acknowledged.values(), key=lambda row: (row['pr'], row['head'], row['run']))
    conflict_pairs = [conflicts[key] for key in sorted(conflicts)]
    return merged, conflict_pairs
