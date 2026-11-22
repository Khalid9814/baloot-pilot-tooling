"""Frozen producer binding registry and pure receipt validation."""
from collections.abc import Mapping
from types import MappingProxyType
import re


_BINDINGS = frozenset({
    'content_sha256', 'pr', 'head', 'attempt', 'fencing_generation',
})
KIND_REQUIRED_BINDINGS = MappingProxyType({
    kind: _BINDINGS
    for kind in ('gate', 'review', 'merge-send-back', 'cloud-review')
})

_FIELDS = frozenset({'kind', *_BINDINGS})
_TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z', re.ASCII)


def validate_receipt(kind, receipt):
    """Validate the exact typed bindings required for a producer receipt."""
    if not isinstance(kind, str) or kind not in KIND_REQUIRED_BINDINGS:
        raise ValueError('unknown producer kind')
    if not isinstance(receipt, Mapping) or set(receipt) != _FIELDS:
        raise ValueError('receipt fields differ')
    if receipt['kind'] != kind:
        raise ValueError('receipt kind differs')
    if not isinstance(receipt['content_sha256'], str) or not re.fullmatch(r'[0-9a-f]{64}', receipt['content_sha256']):
        raise ValueError('invalid content digest')
    if type(receipt['pr']) is not int or receipt['pr'] <= 0:
        raise ValueError('invalid pull request')
    if not isinstance(receipt['head'], str) or not re.fullmatch(r'[0-9a-f]{40}', receipt['head']):
        raise ValueError('invalid head')
    if not isinstance(receipt['attempt'], str) or not _TOKEN.fullmatch(receipt['attempt']):
        raise ValueError('invalid attempt')
    if not isinstance(receipt['fencing_generation'], str) or not re.fullmatch(r'[0-9a-f]{32}', receipt['fencing_generation']):
        raise ValueError('invalid fencing generation')
    return True
