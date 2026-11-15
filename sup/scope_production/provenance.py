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

GITHUB_URL = re.compile(r'https://github\.com/[^\s"\'`<>]+')


def source_fields(slice_):
    # These fields come from the verified root/child/amendment, never a packet.
    return {k:slice_[k] for k in ('objective','expected_files_open','notes','packet_ref',
            'acceptance','source_refs','acceptance_source_refs') if k in slice_}


def declared_pin(fields,aliases):
    pins=set()
    def identity(value):
        if isinstance(value,str) and '@' in value and (value.startswith(('tasks:','codex-tasks/','repo:')) or value.rpartition('@')[0] in aliases):
            name,_,pin=value.rpartition('@')
            if re.fullmatch('[0-9a-f]{64}',pin):return name,pin
        return value,None
    def visit(value):
        if isinstance(value,dict):
            identities=[identity(value[k]) for k in ('source','evidence_url') if k in value]
            if any(isinstance(v,str) and v in aliases for v,pin in identities):
                if any(not isinstance(v,str) or v not in aliases for v,pin in identities):
                    raise ValueError('conflicting scope source identities')
                pins.update(pin for v,pin in identities if pin is not None)
                for key in ('sha256','evidence_sha256'):
                    if key in value:
                        if not isinstance(value[key],str) or not re.fullmatch('[0-9a-f]{64}',value[key]):
                            raise ValueError('invalid scope source pin')
                        pins.add(value[key])
            for item in value.values():visit(item)
        elif isinstance(value,list):
            for item in value:visit(item)
        elif isinstance(value,str):
            for alias in aliases:
                if '://' not in alias:
                    pins.update(re.findall(r'(?<![A-Za-z0-9_./-])'+re.escape(alias)+r'@([0-9a-f]{64})(?![0-9a-f])',value))
    visit(fields)
    if len(pins)>1:raise ValueError('conflicting scope source pins')
    return next(iter(pins),None)


def references(slice_):
    fields=source_fields(slice_)
    def strings(value):
        if isinstance(value, str): yield value
        elif isinstance(value, dict):
            for item in value.values(): yield from strings(item)
        elif isinstance(value, list):
            for item in value: yield from strings(item)
    text = '\n'.join(strings(fields))
    references = set()
    occupied = []
    for match in GITHUB_URL.finditer(text):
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


def citation_strings(value):
    """Clean actual strings before JSON encoding; preserve each line boundary."""
    if isinstance(value,str):
        return GITHUB_URL.sub('',value).splitlines()
    # This is a search projection, not identity data; retain all keys/values
    # without collisions if cleaning two URL keys produces the same text.
    if isinstance(value,dict):return [[citation_strings(k),citation_strings(v)] for k,v in value.items()]
    if isinstance(value,list):return [citation_strings(v) for v in value]
    return value


def snapshot(slice_, provider, base):
    from agreement_sources import verified
    fields=source_fields(slice_)
    documents, total = {}, 0
    for url in references(slice_):
        from .git_reads import github_blob
        raw = github_blob(provider,url,min(MAX_SOURCE_BYTES,MAX_TOTAL_BYTES-total))
        if raw is None:raw = provider.read(url)
        if not isinstance(raw, bytes) or not raw or len(raw) > MAX_SOURCE_BYTES:
            raise ValueError('required scope source is absent or exceeds bounded source budget: '+url)
        pin=declared_pin(fields,{url})
        if pin is not None:verified(raw,pin)
        total += len(raw)
        if total > MAX_TOTAL_BYTES: raise ValueError('required scope references exceed bounded source budget')
        documents[url] = dict(sha256=sha(raw), text=raw.decode('utf-8'))
    from agreement_inputs import citations, cited_pin
    import agreement_sources as trusted
    tree = None
    # Preserve the established generic repo/tasks citation contract. GitHub
    # discovery above has its own explicit source-field allowlist.
    fields={k:v for k,v in slice_.items() if k not in ('scope_measurement','scope_resolution')}
    fields.update({k:slice_.get(k) or [] for k in ('expected_files','new_files')})
    # A pinned GitHub blob URL is already resolved above; never reinterpret its
    # path as a second citation at the current base.
    without_urls={k:v if k in ('expected_files','new_files') else citation_strings(v) for k,v in fields.items()}
    for kind, path in citations(without_urls):
        if kind == 'tasks':
            reference = 'tasks:'+path
            trusted.tasks_path(reference)
            # Validate both structured identities before a fallback pin or read.
            pin = declared_pin(fields,{reference,'codex-tasks/'+path})
            legacy_pin = cited_pin(fields, path)
            if pin and legacy_pin and pin != legacy_pin:raise ValueError('conflicting scope source pins')
            pin = pin or legacy_pin
            from agreement_producer_parts.source_routes import capture_task
            raw = capture_task(provider, reference)
            pin = pin or sha(raw)
            trusted.verified(raw, pin)
            raw = provider.task_document(reference, pin)
        else:
            reference = f'https://github.com/{REPO}/blob/{base}/{path}'
            pin=declared_pin(fields,{reference,'repo:'+path,path})
            if tree is None: tree = inventory(provider, base)
            raw = source(provider, base, path, tree,remaining=MAX_TOTAL_BYTES-total)
            if pin is not None:verified(raw,pin)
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
