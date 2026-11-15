"""Typed source-backed pre-packet scope, distinct from packet-bound resolution."""
import hashlib
import fnmatch
import json
import re
from pathlib import Path
from plan_records import artifact, independent, HEX40, HEX64

PREFIX = 'scope-artifact:'
MAX_FILES = 50000
MAX_SOURCE_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024


def sha(raw): return hashlib.sha256(raw).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def open_entries(slice_):
    entries = slice_.get('expected_files_open', [])
    if entries is None: entries = []
    if not isinstance(entries, list) or any(not isinstance(x, str) or not x.strip() for x in entries):
        raise ValueError('expected_files_open must contain nonempty source-plan strings')
    if entries: return list(entries)
    if not slice_.get('expected_files'):
        objective = slice_.get('objective')
        if not isinstance(objective, str) or not objective.strip():
            raise ValueError('empty scope requires a source-plan objective')
        return ['Measure exact implementation/test paths for objective: '+objective]
    return []


def required(slice_):
    return bool(slice_.get('expected_files_open')) or (slice_.get('kind', 'PR') == 'PR' and
        ('kind' in slice_ or 'expected_files' in slice_) and not slice_.get('expected_files'))


def read_artifact(provider, url):
    """Narrow content-addressed resolver; Provider.file records bytes for replay."""
    if not isinstance(url, str) or not url.startswith(PREFIX): return provider.read(url)
    digest = url[len(PREFIX):]
    if not HEX64.fullmatch(digest): raise ValueError('invalid scope artifact identity')
    raw = provider.file(Path(provider.state)/'plan-scope-artifacts'/(digest+'.json'))
    if len(raw) > MAX_TOTAL_BYTES or sha(raw) != digest:
        raise ValueError('scope artifact bytes/hash differ')
    return raw


def record_artifact(provider, ref):
    return artifact(ref, lambda url: read_artifact(provider, url))


def inventory(provider, base):
    if not isinstance(base, str) or not HEX40.fullmatch(base): raise ValueError('scope base must be exact commit')
    result = provider.git('ls-tree', '-rz', '--full-tree', base)
    if result.returncode or len(result.stdout.encode()) > 8 * 1024 * 1024:
        raise ValueError('scope tree unavailable or exceeds bounded inventory')
    paths = {}
    for record in result.stdout.split('\0'):
        if not record: continue
        meta, path = record.split('\t', 1)
        mode, kind, blob = meta.split()
        if path in paths: raise ValueError('duplicate Git scope tree member')
        paths[path] = dict(mode=mode, kind=kind, blob=blob)
    if len(paths) > MAX_FILES: raise ValueError('scope tree exceeds bounded inventory')
    return paths


def source(provider, base, path, tree):
    from plan_scope_resolution import concrete
    item = tree.get(path)
    if not concrete([path]) or not item or item['kind'] != 'blob' or item['mode'] not in ('100644', '100755'):
        raise ValueError('scope citation must name a regular blob at the measured base')
    result = provider.git('show', base+':'+path)
    if result.returncode: raise ValueError('scope citation missing at measured base')
    raw = result.stdout.encode('utf-8')
    if not raw or len(raw) > MAX_SOURCE_BYTES or b'\0' in raw:
        raise ValueError('scope citation must be bounded nonempty UTF-8 text')
    # Provider.git returns text. Refuse any newline/encoding normalization rather
    # than claiming normalized text is the exact bytes of a cited Git blob.
    blob = hashlib.sha1(b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()
    if blob != item['blob']: raise ValueError('scope citation text differs from exact Git blob bytes')
    return raw


def verify_payload(plan, slice_, payload, provider):
    from plan_scope_resolution import concrete
    sid = slice_['slice_id']
    entries = open_entries(slice_)
    original = slice_.get('expected_files') or []
    if (payload.get('kind') != 'SCOPE_MEASUREMENT' or type(payload.get('version')) is not int or payload['version'] != 1 or
            payload.get('slice_id') != sid or payload.get('objective') != slice_.get('objective') or
            not HEX64.fullmatch(plan.get('_source_sha256', '')) or
            payload.get('source_sha256') != plan['_source_sha256'] or
            payload.get('open_entries') != entries or not entries or
            payload.get('original_expected_files') != original or
            not concrete(payload.get('expected_files')) or
            payload['expected_files'] != sorted(payload['expected_files'])):
        raise ValueError('scope measurement source/objective/open entries/concrete paths differ')
    from .context import owner_constraint
    constraint=owner_constraint(slice_,provider)
    if payload.get('owner_scope')!=constraint:
        raise ValueError('scope proof differs from current PLAN-SCOPE authority')
    if constraint is not None and payload['expected_files']!=constraint['expected_files']:
        raise ValueError('measured paths differ from exact current PLAN-SCOPE authority')
    from .provenance import verify as verify_primary_sources
    verify_primary_sources(slice_, payload, provider)
    from .source_context import digest
    if payload.get('source_context_sha256')!=digest(plan,slice_):
        raise ValueError('scope measurement canonical source context differs')
    base = payload.get('base')
    tree = inventory(provider, base)
    coverage = payload.get('coverage')
    if not isinstance(coverage, list) or len(coverage) != len(entries):
        raise ValueError('scope measurement must resolve every open entry exactly once')
    seen, paths, cache = set(), set(original), {}
    for row in coverage:
        if not isinstance(row, dict): raise ValueError('malformed scope coverage row')
        index = row.get('index')
        if type(index) is not int or index not in range(len(entries)) or index in seen or row.get('entry') != entries[index]:
            raise ValueError('scope coverage missing/duplicate/different open entry')
        seen.add(index)
        if not concrete(row.get('paths')) or not isinstance(row.get('reason'), str) or not row['reason'].strip():
            raise ValueError('each open entry needs concrete paths and source-backed reasoning')
        entry = entries[index]
        if re.fullmatch(r'[A-Za-z0-9_./*?@-]+', entry) and '/' in entry and any(c in entry for c in '*?'):
            if any(not fnmatch.fnmatchcase(path, entry) for path in row['paths']):
                raise ValueError('resolved scope path does not match its exact source-plan glob')
        citations = row.get('citations')
        if not isinstance(citations, list) or not citations: raise ValueError('scope entry requires repository citations')
        for citation in citations:
            if not isinstance(citation, dict) or set(citation) != {'path', 'sha256', 'quote'}:
                raise ValueError('scope citation requires path/hash/exact quote')
            path = citation['path']
            if path not in cache: cache[path] = source(provider, base, path, tree)
            if len(cache) > 60 or sum(map(len, cache.values())) > MAX_TOTAL_BYTES: raise ValueError('scope sources exceed bounded budget')
            quote = citation['quote']
            if (citation['sha256'] != sha(cache[path]) or not isinstance(quote, str) or not quote.strip() or
                    quote.encode('utf-8') not in cache[path]):
                raise ValueError('scope citation hash/quote differs from exact base')
        paths.update(row['paths'])
    if set(payload['expected_files']) != paths:
        raise ValueError('measured paths must equal original exact set plus all resolved entries')
    new = sorted(p for p in paths if p not in tree)
    if payload.get('new_paths') != new: raise ValueError('new scope paths must be declared explicitly')
    for path in paths:
        if path.startswith('-') or '.git' in path.split('/'):
            raise ValueError('scope paths cannot name Git metadata or option-like names')
        if path in tree and (tree[path]['kind'] != 'blob' or tree[path]['mode'] not in ('100644', '100755')):
            raise ValueError('scope cannot select a symlink/gitlink')
        if any('/'.join(path.split('/')[:n]) in tree for n in range(1, len(path.split('/')))):
            raise ValueError('new scope path has an existing non-directory ancestor')
    author = payload.get('author')
    if not isinstance(author, dict) or author.get('agent') != 'supervisor' or not author.get('instance'):
        raise ValueError('scope assembly needs an identified supervisor')
    measured = payload.get('measurement_agent')
    if (not isinstance(measured, dict) or measured.get('agent') not in ('Codex', 'Claude') or
            not all(isinstance(measured.get(k), str) and measured[k] for k in ('model', 'instance')) or
            measured['instance'] == author['instance']):
        raise ValueError('measurement must identify its separate model session')
    return dict(base=base, source_sha256=payload['source_sha256'], open_sha256=sha(encoded(entries)),
                original_expected_files=original)


def validate_record(plan, slice_, record, provider, *, _history=0):
    payload = record_artifact(provider, record['proposal'])
    metadata = verify_payload(plan, slice_, payload, provider)
    from . import proof_policy
    measured = proof_policy.measurement(plan, slice_, payload, provider)
    reviews = [record_artifact(provider, r) for r in record.get('reviews', [])]
    if (len(reviews) != 2 or not all(isinstance(r.get('reviewer'), dict) for r in reviews) or
            {r['reviewer'].get('agent') for r in reviews} != {'Codex', 'Claude'} or
            len({r['reviewer'].get('instance') for r in reviews}) != 2 or
            any(r['reviewer'].get('instance') == payload['measurement_agent']['instance'] or
                r.get('kind') != 'SCOPE_MEASUREMENT_REVIEW' or r.get('findings') != [] or
                not isinstance(r.get('reason'), str) or not r['reason'].strip() or
                r.get('open_entries_sha256') != metadata['open_sha256'] or
                not independent(r, payload['author'], slice_['slice_id'], record['proposal']['evidence_sha256'],
                                payload['base'], slice_['objective']) for r in reviews)):
        raise ValueError('scope measurement needs two independent exact-payload reviews covering all open entries')
    proof_policy.reviews(payload, reviews, record['proposal']['evidence_sha256'], provider, measured)
    metadata['evidence_sha256'] = record['proposal']['evidence_sha256']
    metadata['isolation_proofs'] = [payload['discovery_proof'], payload['measurement_proof'], *[r['proof'] for r in reviews]]
    from .partitions import validate_history
    validate_history(plan,slice_,record,provider,payload,metadata,_history)
    return payload, metadata
