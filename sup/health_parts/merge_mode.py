"""Read-only effective completion policy; never authorizes or activates rollout.

Installed plans require their full canonical completion verifier regardless of the
independent fallback marker. The legacy virgin/explicit staged fallback remains
intentional; a future bound activation protocol must not be inferred here.
"""
import json
from pathlib import Path


def plan_state(path, state):
    """Observe availability/schema only, never claim canonical plan admission."""
    path=Path(path)
    try:
        if path.is_symlink():return 'unavailable'
        if not path.exists():
            marker=Path(state)/'enforcement-plan-installed'
            return 'lost' if marker.exists() or marker.is_symlink() else 'missing'
        if not path.is_file():return 'unavailable'
        obj=json.loads(path.read_text())
        return ('installed' if isinstance(obj,dict) and isinstance(obj.get('slices'),list)
                and isinstance(obj.get('execution_policy'),dict) else 'unavailable')
    except (OSError,ValueError):return 'unavailable'


def effective_enforcement_mode(state, plan='missing', require_completion=False):
    """Mirror gate precedence without modifying markers or accepting evidence."""
    if plan not in ('installed','missing','lost','unavailable'):
        raise ValueError('invalid plan lifecycle observation')
    root=Path(state);marker=root/'enforce-merge-record';history=root/'merge-record-activated'
    try:
        activated=history.exists() or history.is_symlink()
        invalid_history=history.is_symlink() or (activated and not history.is_file())
    except OSError:activated=True;invalid_history=True
    try:
        if marker.is_symlink() or (marker.exists() and not marker.is_file()):mode='invalid'
        elif not marker.exists():mode='absent'
        else:
            mode=marker.read_text().strip()
            if mode not in ('enforce','staged'):mode='invalid'
    except OSError:mode='invalid'
    policy=dict(plan=plan,marker=mode,activated=activated,required=False,refused=False,reason='')
    if plan in ('lost','unavailable'):
        policy.update(refused=True,reason='installed plan lost; merges refused' if plan=='lost' else 'plan unavailable; merges refused')
    elif plan=='installed' or require_completion:
        policy.update(required=True,reason='installed-plan completion required' if plan=='installed' else 'explicit completion required')
    elif invalid_history:
        policy.update(refused=True,reason='invalid merge-record activation history')
    elif mode=='invalid':
        policy.update(refused=True,reason='invalid enforce-merge-record marker; merge refused')
    elif mode=='absent' and activated:
        policy.update(refused=True,reason='lost previously activated merge-record policy; merge refused')
    elif mode=='enforce':policy.update(required=True,reason='independent completion required')
    else:
        reason=('staged default pending supervisor live probe' if mode=='absent' else 'emergency staged kill switch is set')
        policy['reason']='UNENFORCED_MERGE_RECORD: '+reason
    policy['fallback_history_invalid']=invalid_history
    return policy


def health_alert(policy):
    if policy['refused']:return 'CRIT',policy['reason']
    if not policy['required']:return 'CRIT',policy['reason']
    if policy['marker']=='enforce' and not policy['fallback_history_invalid']:return None
    # A deferred independent rollout is not an unprotected installed-plan merge.
    fallback=('invalid' if policy['fallback_history_invalid'] or policy['marker']=='invalid' else
              'lost activated policy' if policy['marker']=='absent' and policy['activated'] else 'staged')
    return 'WARN',policy['reason']+'; independent fallback '+fallback+'; activation/probe qualification not established by this health observation'
