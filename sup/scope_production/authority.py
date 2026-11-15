"""Canonical current source authority immediately before effects and installation."""
from .contract import open_entries


def current(provider,sid,base):
    from agreement_producer_parts.task_context import measurement_source
    return measurement_source(provider,sid,base)


def source(plan,row,provider,base):
    canonical,effective,view,replacement=current(provider,row['slice_id'],base)
    if canonical!=row or effective.get('_source_sha256')!=plan.get('_source_sha256'):
        raise ValueError('scope source differs from current approved canonical row')
    return view,replacement


def phase(provider,stage,request):
    """Match current declared source bytes before effects or reuse of old proof."""
    review=stage in ('review-codex','review-claude')
    if stage not in ('discover','measure','review-codex','review-claude') or not isinstance(request,dict):
        raise ValueError('scope phase source has an invalid stage/request')
    value=request['proposal'] if review else request
    canonical,plan,view,replacement=current(provider,value['slice_id'],value['base'])
    expected=dict(slice_id=canonical['slice_id'],objective=canonical['objective'],
        source_sha256=plan['_source_sha256'],original_expected_files=canonical.get('expected_files') or [],
        open_entries=open_entries(canonical))
    if any(value.get(key)!=item for key,item in expected.items()):
        raise ValueError('scope phase source changed since current canonical approval')
    from .context import owner_constraint
    if value.get('owner_scope')!=owner_constraint(canonical,view):
        raise ValueError('current PLAN-SCOPE changed before model phase')
    from .provenance import snapshot,descriptors
    primary=snapshot(canonical,view,value['base'])
    if value.get('primary_sources')!=(descriptors(primary) if review else primary):
        raise ValueError('scope phase primary sources differ from current approved context')
    if review and request.get('primary_sources')!=primary:
        raise ValueError('scope review primary source bytes differ from current approved context')
    from .source_context import canonical as context, digest
    if (value.get('source_context_sha256')!=digest(plan,canonical) or
            request.get('source_context')!=context(plan,canonical)):
        raise ValueError('scope phase canonical source context differs from current approval')
    return view,replacement


def current_base(provider,base):
    """Product writer/effect guard only; historical proof/Replay stays sealed."""
    import re
    result=provider.git('rev-parse','origin/main^{commit}')
    if (not isinstance(base,str) or not re.fullmatch('[0-9a-f]{40}',base) or
            result.returncode or result.stdout.strip()!=base):
        raise ValueError('trusted current base changed or is unavailable')


def subject(provider,value):
    return phase(provider,'discover',value)


from contextlib import contextmanager


@contextmanager
def unchanged(provider,*,base=None):
    """Refuse authority/source changes across lengthy full-proof verification."""
    import json
    from pathlib import Path
    from agreement_sources import V53_FILE
    from agreement_producer_parts.source_routes import KEY
    def snapshot():
        raw=provider.inputs[KEY];routes=json.loads(raw);owner=provider.owner
        return (raw,owner.ledger(),owner.chain(),owner.checkpoint(),
                provider.file(Path(routes['plan'])),provider.file(Path(routes['tasks'])/V53_FILE),
                provider.file(Path(routes['completions']),missing=b''))
    if base is not None:current_base(provider,base)
    before=snapshot()
    yield
    if base is not None:current_base(provider,base)
    if snapshot()!=before:raise ValueError('scope authority/source changed during full proof verification')
