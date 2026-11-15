"""Resolve explicit source-plan GitHub references before any scope model call.

These bodies are measurement/review context only. Proposal artifacts preserve
references and hashes, never copy a referenced candidate packet into positions.
Owner authority still comes from the adopted source plan/chained decisions.
"""
import json
import re
from .contract import MAX_SOURCE_BYTES, MAX_TOTAL_BYTES, sha, inventory, source
from agreement_sources import PLAN_ISSUE
from plan_evidence import REPO


def references(slice_):
    # Do not harvest output paths, derived overlays or a model's suggestions.
    fields = {k:slice_[k] for k in ('objective', 'expected_files_open', 'notes', 'packet_ref') if k in slice_}
    def strings(value):
        if isinstance(value, str): yield value
        elif isinstance(value, dict):
            for item in value.values(): yield from strings(item)
        elif isinstance(value, list):
            for item in value: yield from strings(item)
    text = '\n'.join(strings(fields))
    references = set()
    occupied = []
    for match in re.finditer(r'https://github\.com/[^\s"<>]+', text):
        value = match[0].rstrip(').,;')
        if not value.startswith('https://github.com/'+REPO+'/'):
            raise ValueError('scope source-plan reference belongs to an unsupported repository')
        # Provider.read enforces full commit or exact issue/comment identity.
        references.add(value); occupied.append(match.span())
    for match in re.finditer(r'#([1-9][0-9]*)\s+c([1-9][0-9]*)\b', text):
        references.add(f'https://github.com/{REPO}/issues/{match[1]}#issuecomment-{match[2]}')
        occupied.append(match.span())
    for match in re.finditer(r'\bc([1-9][0-9]{5,})\b', text):
        if any(a <= match.start() < b for a,b in occupied): continue
        # The source plan's documented administrative issue is #1527; do not
        # infer a repository or issue number from a model response.
        references.add(f'https://github.com/{REPO}/issues/{PLAN_ISSUE}#issuecomment-{match[1]}')
    return sorted(references)


def snapshot(slice_, provider, base):
    documents, total = {}, 0
    for url in references(slice_):
        raw = provider.read(url)
        if not isinstance(raw, bytes) or not raw or len(raw) > MAX_SOURCE_BYTES:
            raise ValueError('required scope source is absent or exceeds bounded source budget: '+url)
        total += len(raw)
        if total > MAX_TOTAL_BYTES: raise ValueError('required scope references exceed bounded source budget')
        documents[url] = dict(sha256=sha(raw), text=raw.decode('utf-8'))
    from agreement_inputs import citations, cited_pin
    import agreement_sources as trusted
    tree = None
    fields = {k:v for k,v in slice_.items() if k not in ('scope_measurement', 'scope_resolution')}
    # A pinned GitHub blob URL is already resolved above; never reinterpret its
    # path as a second citation at the current base.
    without_urls = json.loads(re.sub(r'https://github\.com/[^\s"<>]+', '', json.dumps(fields, ensure_ascii=False)))
    for kind, path in citations(without_urls):
        if kind == 'tasks':
            reference = 'tasks:'+path
            trusted.tasks_path(reference)
            # Inventory the first read as well as the verified regular read, so
            # replay has both exact inputs; an explicit existing pin is honored.
            from agreement_producer_parts.source_routes import KEY
            from pathlib import Path
            routes=json.loads(provider.inputs[KEY])
            raw = provider.file(Path(routes['tasks'])/path)
            pin = cited_pin(slice_, path) or sha(raw)
            trusted.verified(raw, pin)
            raw = provider.task_document(reference, pin)
        else:
            if tree is None: tree = inventory(provider, base)
            raw = source(provider, base, path, tree)
            reference = f'https://github.com/{REPO}/blob/{base}/{path}'
        if not raw or len(raw) > MAX_SOURCE_BYTES:
            raise ValueError('required scope file citation is empty or exceeds bounded source budget')
        total += len(raw)
        if total > MAX_TOTAL_BYTES: raise ValueError('required scope references exceed bounded source budget')
        documents[reference] = dict(sha256=sha(raw), text=raw.decode('utf-8'))
    return documents


def descriptors(documents):
    return [dict(source=url, sha256=row['sha256']) for url,row in sorted(documents.items())]


def verify(slice_, payload, provider):
    expected = descriptors(snapshot(slice_, provider, payload.get('base')))
    if payload.get('primary_sources') != expected:
        raise ValueError('scope measurement omitted/changed an explicitly cited source-plan reference')
