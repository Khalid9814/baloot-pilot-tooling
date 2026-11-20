"""Real landed-source producer; independent expectations are caller custody."""
from dataclasses import dataclass, asdict
import json
import os
from pathlib import Path
import re

import landing
from .model import code_member, digest, source_identity
from . import store as _store


@dataclass(frozen=True)
class ExpectedSource:
    """Facts from code-owned source/channel, NEVER parsed from incoming view."""
    commit: str
    generation: str
    trusted_base: str
    landed_generation: str
    receipt_sha256: str

    def __post_init__(self):
        for name,value in asdict(self).items():
            length = 40 if name in ('commit', 'trusted_base') else 64
            if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{'+str(length)+'}', value):
                raise ValueError('invalid independent source expectation: '+name)
        if self.commit == self.trusted_base:raise ValueError('trusted base cannot be the candidate commit')

    def record(self):
        return asdict(self)


def check_receipt(raw, expected):
    if digest(raw) != expected.receipt_sha256:raise ValueError('original source receipt differs')
    receipt = json.loads(raw)
    if (receipt.get('commit') != expected.commit or receipt.get('previous') != expected.trusted_base or
            receipt.get('generation') != expected.landed_generation):
        raise ValueError('qualified source context differs')
    return receipt


def verified_landing(deployment, expected, receipt):
    """Full source verification plus actual mounted companion identities.

    The legacy lexical alias comparison cannot represent run-landed's fixed
    current mount. Replace only that comparison, never the complete verifier.
    There is no caller flag permitting missing/unchecked aliases.
    """
    previous = (deployment/'current').resolve(strict=True)
    generation = landing.verify_active(deployment, expected.commit, check_aliases=False, allow_sync=True)
    path = deployment/'receipts'/(expected.landed_generation+'.json')
    if (generation != previous or generation.name != expected.landed_generation or
            _store.regular(path)[0] != receipt or (deployment/'current').resolve(strict=True) != generation):
        raise ValueError('source receipt/pointer changed across full verification')
    aliases = check_receipt(receipt, expected).get('companion_aliases', {})
    if not isinstance(aliases, dict) or set(aliases)-set(landing.ALIAS_DIRS):
        raise ValueError('invalid qualified companion alias inventory')
    for name, source in aliases.items():
        if not isinstance(source, str):raise ValueError('invalid qualified companion alias path')
        alias = Path(source);target = generation/'codex-tasks'/name
        if not alias.is_absolute() or not alias.is_symlink() or not os.path.samefile(alias, target):
            raise ValueError('companion alias differs from actual qualified object: '+name)
    if _store.regular(path)[0] != receipt or (deployment/'current').resolve(strict=True) != generation:
        raise ValueError('source receipt/pointer changed during alias verification')
    return generation


def produce_from_landed(deployment, destination, expected):
    """Copy only after complete real verification; no env/role/readonly bypass.

    Supervisor supplies deployment and independent expectation through its trusted
    task/channel. A self-consistent local view/receipt cannot select these facts.
    This inactive API cannot launch, mount, grant Owner, or publish a Task.
    """
    if not isinstance(expected, ExpectedSource):raise ValueError('independent ExpectedSource required')
    deployment = _store.physical(deployment)
    receipt_path = deployment/'receipts'/(expected.landed_generation+'.json')
    receipt, _ = _store.regular(_store.physical(receipt_path));check_receipt(receipt, expected)
    generation = verified_landing(deployment, expected, receipt)
    if generation.name != expected.landed_generation:raise ValueError('landed source generation differs')
    if _store.regular(receipt_path)[0] != receipt:raise ValueError('source receipt changed during verification')
    contents = {};modes = {};types = {};budget = _store.CaptureBudget(_store.MAX_TOTAL_BYTES)
    # verify_active checked the complete regular-only landed inventory. Traverse
    # its bound manifest, not ambient aliases or environment-selected tooling.
    for name in check_receipt(receipt, expected)['manifest']:
        if not name.startswith(('baloot-autopilot3/', 'codex-tasks/')):continue
        try:code_member(name)
        except ValueError:
            # Only declared runtime placeholders may be omitted, never unknown
            # malformed member names. The existing source API omits these too.
            from .model import pilot_runtime_member, COMPANION_RUNTIME
            relative = Path(name).parts[1:]
            if name.startswith('baloot-autopilot3/') and pilot_runtime_member(Path(*relative)):continue
            if name.startswith('codex-tasks/') and any('/'.join(relative) == p or '/'.join(relative).startswith(p+'/') for p in COMPANION_RUNTIME):continue
            raise
        raw, mode = _store.regular(_store.physical(generation/name), budget)
        contents[name] = raw;modes[name] = mode & ~0o222;types[name] = 'file'
    if source_identity(contents, expected.commit, modes, types) != expected.generation:
        raise ValueError('qualified source identity differs')
    source_record, _ = _store.regular(_store.physical(generation/'generation.json'))
    if json.loads(source_record) != dict(schema=1, commit=expected.commit, generation=expected.generation):
        raise ValueError('qualified source identity record differs')
    if (verified_landing(deployment, expected, receipt) != generation or
            _store.regular(receipt_path)[0] != receipt):raise ValueError('source changed while exporting')
    return _store.write_raw(destination, contents, modes, types, receipt, expected)
