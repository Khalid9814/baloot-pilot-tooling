"""Complete pre-scope source identity; a digest is never an authority grant.

Callers supply the full row produced by current canonical construction:
measurement_source before effects, or apply_scopes before its own overlay.
No source-field allowlist or stripping of caller-supplied output is permitted.
Current membership, MINI/pure lineage and Owner approvals stay independently
verified by those constructors. The complete row includes their source ids.
"""
import copy
from .contract import encoded,sha


def canonical(plan,row):
    if any(key in row for key in ('scope_measurement','scope_resolution','scope_resolution_problem','split_children')):
        raise ValueError('scope source context requires a canonical pre-scope row')
    return dict(version=1,source_sha256=plan['_source_sha256'],row=copy.deepcopy(row))


def digest(plan,row):
    return sha(encoded(canonical(plan,row)))
