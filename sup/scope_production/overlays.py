"""Full-proof scope transport; these helpers never establish slice membership."""
import copy
from .contract import record_artifact


def record_id(record,provider):
    if not isinstance(record,dict):return None
    if record.get('_scope_id') is not None:return record['_scope_id']
    try:
        sid=record_artifact(provider,record['proposal']).get('slice_id')
        return sid if isinstance(sid,str) else None
    except (ValueError,KeyError,TypeError,OSError):
        # A corrupt legacy artifact must still block its named slice. This
        # unverified name is diagnostic only, never passed as proof authority.
        import json
        from .contract import PREFIX,MAX_TOTAL_BYTES
        try:
            url=record['proposal']['evidence_url']
            if not isinstance(url,str) or url.startswith(PREFIX):return None  # local wrappers carry _scope_id
            raw=provider.read(url)
            if len(raw)>MAX_TOTAL_BYTES:return None
            value=json.loads(raw)
            sid=value.get('slice_id') if isinstance(value,dict) else None
            return sid if isinstance(sid,str) else None
        except (ValueError,KeyError,TypeError,OSError):return None


def scoped(plan,provider,records):
    from plan_scope_resolution import apply_scopes
    view=copy.copy(provider);view.plan=plan;view.scope_proposals=lambda:records
    if getattr(provider,'owner',None) is not None:
        view.owner=copy.copy(provider.owner);view.owner.plan=plan
    return apply_scopes(plan,view)
