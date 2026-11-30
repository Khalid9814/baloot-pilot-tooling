"""Read-only effective completion policy; never authorizes or activates rollout.

Installed plans require their full canonical completion verifier regardless of the
independent fallback marker. An absent marker or legacy staged string is not
authorization: only a current exact Owner declaration can grant that exception.
"""
import json
from pathlib import Path
from repair_lifecycle.records import read


def plan_state(path, state):
    """Observe availability/schema only, never claim canonical plan admission."""
    path=Path(path)
    try:
        if path.is_symlink():return 'unavailable'
        if not path.exists():
            marker=Path(state)/'enforcement-plan-installed'
            return 'lost' if marker.exists() or marker.is_symlink() else 'missing'
        if not path.is_file():return 'unavailable'
        raw=read(path,4194304)
        if raw is None:
            return 'unavailable'
        obj=json.loads(raw.decode('utf-8'))
        return ('installed' if isinstance(obj,dict) and isinstance(obj.get('slices'),list)
                and isinstance(obj.get('execution_policy'),dict) else 'unavailable')
    except (OSError,ValueError,RecursionError):
        return 'unavailable'


def effective_enforcement_mode(state, plan='missing', require_completion=False, *, repo=None, pr=None):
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
    elif activated:
        policy.update(refused=True,reason='previously activated policy cannot downgrade to staged')
    else:
        try:
            from health_parts.merge_rollout_runtime import current_policy
            authority=current_policy(root,repo=repo,pr=pr)
            if authority['purpose']!='staged':raise ValueError('activation marker/selection differs')
            policy.update(rollout=authority,reason='bounded Owner-authorized independent staging until '+authority['expires_at'])
        except (OSError,ValueError,KeyError,TypeError) as error:
            policy.update(refused=True,reason='independent staging held: '+str(error))
    if policy['required'] and mode=='enforce' and not invalid_history:
        try:
            from health_parts.merge_rollout_runtime import current_policy
            authority=current_policy(root,repo=repo,pr=pr)
            if authority['purpose']!='activate':raise ValueError('no reviewed activation record')
            policy['rollout']=authority
        except (OSError,ValueError,KeyError,TypeError) as error:
            policy['rollout_problem']=str(error)
    policy['fallback_history_invalid']=invalid_history
    return policy


def health_alert(policy):
    if policy['refused']:return 'CRIT',policy['reason']
    if not policy['required']:return 'CRIT',policy['reason']
    if policy['marker']=='enforce' and not policy['fallback_history_invalid']:
        if policy.get('rollout',{}).get('purpose')=='activate':return None
        # A restrictive marker enforces safety, but is not an executable probe
        # receipt or reviewed activation. Report the distinction honestly.
        return 'WARN',policy['reason']+'; reviewed activation requires current bound rollout observation'
    # A deferred independent rollout is not an unprotected installed-plan merge.
    fallback=('invalid' if policy['fallback_history_invalid'] or policy['marker']=='invalid' else
              'lost activated policy' if policy['marker']=='absent' and policy['activated'] else 'staged')
    return 'WARN',policy['reason']+'; independent fallback '+fallback+'; activation/probe qualification not established by this health observation'
