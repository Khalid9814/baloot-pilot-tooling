"""One effective plan-slice scope contract; the frozen plan is never mutated.

Read the latest chained plan-scope subject, never search backwards for a yes.
Invalid/unverifiable decisions retain the plan set plus an error: consumers must
refuse on that error, including when the candidate happens to match the plan.
Missing decisions retain the plan set without an error. No registry is needed.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json

from packet_fields import EXACT_PATH
from plan_owner import CHAIN, PAIR, plan_scope_subject
from queue_registry import receipt


def canonical(paths):
    from plan_pr import exact_scope
    return (exact_scope(paths) and all(EXACT_PATH.fullmatch(p) and
            all(part not in ('.','..') for part in p.split('/')) for p in paths))


def owner_expected_files(slice_, owner):
    """Return expected_files/evidence_url/error; errors never authorize a scope."""
    paths = slice_.get('expected_files')
    result = dict(expected_files=list(paths) if isinstance(paths,list) else paths,
                  evidence_url=None, error=None)
    try:
        sid = slice_['slice_id']
        blocks = [(span, block) for span, block in owner.blocks() if plan_scope_subject(sid,block)] if owner is not None else []
        if not blocks:
            # Reviewed plan/packet scopes include literal framework route brackets.
            # Owner PLAN-SCOPE decisions retain their stricter canonical contract.
            from plan_scope_resolution import concrete
            if paths and not concrete(paths):raise ValueError('plan expected_files is not a canonical exact path set (placeholder)')
            return result
        span, block = blocks[-1]
        pair = PAIR.fullmatch(block)
        prefix = f'Approve plan scope for {sid} EXPECTED_FILES: '
        if not pair or not pair[2].startswith(prefix) or not pair[2].endswith('?'):
            raise ValueError('malformed plan-scope question/answer')
        approved = json.loads(pair[2][len(prefix):-1])
        if not canonical(approved) or approved != sorted(approved):
            raise ValueError('plan-scope files must be a sorted unique canonical exact path set')
        if pair[2] != prefix+json.dumps(approved)+'?':
            raise ValueError('plan-scope question differs from canonical bytes')
        reference = 'ledger:'+CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        evidence = receipt(owner,reference)
        owner.approved(sid,dict(evidence,kind='PLAN-SCOPE',expected_files=approved))
        result.update(evidence,expected_files=approved)
    except (ValueError,KeyError,TypeError,OSError) as error:
        result['error'] = 'plan scope refused: '+str(error)
    return result


def effective_expected_files(slice_, owner, *, base=None):
    """Readiness is separate from authority; current Owner refusal takes precedence."""
    result=owner_expected_files(slice_,owner)
    if result['error']:return result
    try:
        from scope_production.contract import required,open_entries,sha,encoded
        if required(slice_) or slice_.get('scope_measurement'):
            measurement=slice_.get('scope_measurement')
            if not isinstance(measurement,dict):
                raise ValueError('SCOPE_MEASUREMENT_REQUIRED: EXPECTED_FILES requires reviewed measurement for every open entry')
            original=dict(slice_,expected_files=measurement.get('original_expected_files',slice_.get('expected_files')))
            if measurement.get('open_sha256')!=sha(encoded(open_entries(original))) or not measurement.get('evidence_sha256'):
                raise ValueError('SCOPE_MEASUREMENT_REQUIRED: EXPECTED_FILES open entries need exact-source proof and independent reviews')
            if base is not None and measurement.get('base')!=base:
                raise ValueError('SCOPE_MEASUREMENT_REQUIRED: EXPECTED_FILES verified scope needs renewal at current base')
    except (ValueError,KeyError,TypeError,OSError) as error:
        result['error']='plan scope refused: '+str(error)
    return result
