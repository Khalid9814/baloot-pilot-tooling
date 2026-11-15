"""Retain and replay exact isolation members through Provider.file, never live fallback."""
import json
from pathlib import Path
import re
import tempfile
from isolate_parts.scope_contract import request, verify_reply, proof_snapshot
from .contract import sha, encoded, PREFIX, read_artifact

PROOF_PREFIX = 'scope-proof:'
MEMBER_LIMIT = 32 * 1024 * 1024
TOTAL_LIMIT = 128 * 1024 * 1024
COUNT_LIMIT = 1024


def read_member(provider, ref):
    if not isinstance(ref, dict) or set(ref) != {'evidence_url','evidence_sha256'}:
        raise ValueError('scope proof member reference shape differs')
    digest = ref['evidence_sha256']
    if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest) or ref['evidence_url'] != PROOF_PREFIX+digest:
        raise ValueError('scope proof member needs canonical content address')
    raw = provider.file(Path(provider.state)/'plan-scope-proof-files'/digest)
    if not isinstance(raw,bytes) or len(raw)>MEMBER_LIMIT or sha(raw)!=digest:
        raise ValueError('scope proof member bytes/hash differ')
    return raw


def manifest(provider, ref):
    value = json.loads(read_artifact(provider, ref['evidence_url']))
    if sha(encoded(value)) != ref['evidence_sha256'] or value.get('kind') != 'SCOPE_ISOLATION_PROOF':
        raise ValueError('scope proof manifest identity differs')
    files = value.get('files')
    if not isinstance(files,dict) or not 1 <= len(files) <= COUNT_LIMIT or any(
            not isinstance(n,str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*',n) or n in ('.','..') for n in files):
        raise ValueError('scope proof member inventory differs')
    return value


def consume(provider, ref, *, raw=None, base=None, agent=None, model=None, stage=None):
    """Private rehydration; proof bytes become replay inputs before full verification."""
    value = manifest(provider, ref)
    members = {}; total = 0
    for name, member in value['files'].items():
        data = read_member(provider,member);total += len(data)
        if total>TOTAL_LIMIT:raise ValueError('scope proof exceeds total byte budget')
        members[name] = data
    exact = members.get('analysis-request.json')
    if exact is None or (raw is not None and exact != raw):raise ValueError('scope proof request bytes differ')
    envelope = json.loads(exact)
    base = envelope['base'] if base is None else base
    agent = envelope['agent'] if agent is None else agent
    model = envelope['model'] if model is None else model
    request(exact,sha(exact),base=base,agent=agent,model=model)
    if stage is not None and envelope['stage'] != stage:raise ValueError('scope proof stage differs')
    with tempfile.TemporaryDirectory(prefix='scope-proof-replay-') as temp:
        root = Path(temp); evidence = root/'evidence';evidence.mkdir()
        for name,data in members.items():(evidence/name).write_bytes(data)
        answer = root/'answer.json';answer.write_bytes(members['analysis-response.json'])
        reply = verify_reply(answer,evidence,sha(exact),base=base,agent=agent,model=model)
    if value.get('request_sha256') != sha(exact):raise ValueError('scope proof envelope binding differs')
    return dict(reply,envelope=envelope,proof=ref)


def capture(state, evidence, raw):
    """Called after current invocation proof passes; immutable manifest binds every byte."""
    with proof_snapshot(evidence,member_limit=MEMBER_LIMIT,total_limit=TOTAL_LIMIT,count_limit=COUNT_LIMIT) as saved:
        return _capture(state,saved,raw)


def _capture(state,evidence,raw):
    from .storage import regular_directory, immutable, retain
    evidence = Path(evidence)
    if evidence.is_symlink():raise ValueError('symlinked scope proof directory')
    envelope=json.loads(raw)
    verify_reply(evidence/'analysis-response.json',evidence,sha(raw),base=envelope['base'],
                 agent=envelope['agent'],model=envelope['model'])
    receipt=json.loads((evidence/'receipt.json').read_bytes())
    names=set(receipt['files'])|{'receipt.json'}
    if len(names)>COUNT_LIMIT or {p.name for p in evidence.iterdir()} != names:
        raise ValueError('scope proof must retain its exact regular-file inventory')
    directory=regular_directory(Path(state)/'plan-scope-proof-files');files={};total=0
    for name in sorted(names):
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]*',name):raise ValueError('scope proof filename is not canonical')
        path=evidence/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size>MEMBER_LIMIT:
            raise ValueError('scope proof member is nonregular or exceeds byte budget')
        data=path.read_bytes();total+=len(data)
        if total>TOTAL_LIMIT:raise ValueError('scope proof exceeds total byte budget')
        digest=sha(data);immutable(directory/digest,data)
        files[name]=dict(evidence_url=PROOF_PREFIX+digest,evidence_sha256=digest)
    return retain(state,dict(kind='SCOPE_ISOLATION_PROOF',request_sha256=sha(raw),files=files))
