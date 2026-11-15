"""Immutable cause/input checkpoints, independent of retry epochs and clocks."""
import hashlib
import re
from pathlib import Path
from .records import digest, read
from .rounds import current, ledger

KINDS = {'round-limit', 'size', 'nochange', 'policy', 'regate'}


def observations(state, pr, *, include_handled=False):
    result = {}
    for path in sorted(Path(state).glob(f'ESCALATE-{pr}*')):
        if not re.fullmatch(r'ESCALATE-' + str(pr) + r'(?:[.-].*)?', path.name): continue
        if '.handled-' in path.name and not include_handled: continue
        raw = read(path, 256 * 1024)
        if raw is not None: result[path.name] = hashlib.sha256(raw).hexdigest()
    return result


def legacy_incident_matches(state, pr, incident, observed=None):
    """Read-only compatibility for the exact old open+handled inventory hash.

    New stops use open observations only. Never rewrite a persisted grant or
    infer historical identity from epoch/file clocks. Any new or changed open
    bytes alter both admissible hashes and require their own disposition.
    """
    observed = observations(state, pr) if observed is None else observed
    digest_values = lambda values: hashlib.sha256('\n'.join(sorted(values.values())).encode()).hexdigest()
    if digest_values(observed) == incident: return True
    historical = observations(state, pr, include_handled=True)
    return bool(set(historical)-set(observed) and digest_values(historical) == incident)


def source_identity(pr,row,kind,inputs):
    boundary=len(ledger(row)['attempts']) if 'rounds' in row else None
    return dict(pr=int(pr),kind=kind,inputs_sha256=inputs,boundary=boundary)


def stop(state, pr, row, kind, inputs, *, reuse=False):
    if kind not in KINDS or not re.fullmatch('[0-9a-f]{64}', inputs):
        raise ValueError('typed repair cause and immutable input signature required')
    source=source_identity(pr,row,kind,inputs)
    identity = digest(source)
    history = row.setdefault('checkpoints', [])
    previous = next((item for item in history if item['id'] == identity), None)
    if previous is None:
        primary=Path(state)/f'ESCALATE-{pr}'
        prior=read(primary,256*1024)
        marker=f'{pr} '+('split-checkpoint' if kind in ('round-limit','size') else 'nochange-owner')+f' kind={kind} checkpoint={identity}\n'
        observed=observations(state,pr)
        observed[primary.name]=hashlib.sha256(marker.encode()).hexdigest()
        previous = dict(id=identity, source=source, count=current(state, pr, row),
                        marker=marker, prior_escalation=None if prior is None else prior.hex(),
                        disposition='split' if kind in ('round-limit', 'size') else 'continue-or-stop',
                        observations=observed)
        history.append(previous)
    else:
        observed=observations(state,pr)
        old=None if previous['prior_escalation'] is None else hashlib.sha256(bytes.fromhex(previous['prior_escalation'])).hexdigest()
        primary=f'ESCALATE-{pr}'
        if any(previous['observations'].get(name)!=sha and not (name==primary and sha==old)
               for name,sha in observed.items()):
            raise ValueError('same repair checkpoint has different open incident content')
    row['checkpoint'] = identity
    row['incident_sha256'] = identity
    if reuse and (not row.get('grant') or row.get('grant_checkpoint')!=identity or row['stopped']):
        raise ValueError('continuation reuse requires the unchanged granted checkpoint')
    row['stopped'] = not reuse
    return previous


def selected(row):
    identity = row.get('checkpoint')
    if identity is None: return None
    values = [r for r in row.get('checkpoints', []) if r.get('id') == identity]
    if len(values) != 1 or digest(values[0].get('source')) != identity:
        raise ValueError('invalid canonical repair checkpoint')
    return values[0]


def check_current(state, pr, row):
    checkpoint = selected(row)
    observed = observations(state, pr)
    if checkpoint is not None:
        if any(checkpoint['observations'].get(name) != sha for name, sha in observed.items()):
            raise ValueError('new policy incident requires a distinct disposition')
        return checkpoint
    # Legacy continuation has a content-bound incident but no typed receipt.
    # Preserve its immutable archive after a handled rename; any new open
    # observation must match its original digest, independent of file clocks.
    if observed and row.get('incident_sha256'):
        if not legacy_incident_matches(state, pr, row['incident_sha256'], observed):
            raise ValueError('new incident content after legacy continuation')
    return None


def question_checkpoint(state, pr, row):
    checkpoint = selected(row)
    if checkpoint is not None:return checkpoint['count']
    if 'rounds' in row and row.get('incident_sha256'):
        return ledger(row)['adoption']['legacy_anchor']['checkpoint']
    return current(state,pr,row)


def continuation_ceiling(state, pr, row, checkpoint_count, allowance):
    checkpoint = check_current(state, pr, row)
    if checkpoint is None and 'rounds' in row:
        rounds=ledger(row);anchor=rounds['adoption']['legacy_anchor']
        if anchor['incident']!=row.get('incident_sha256','') or anchor['checkpoint']!=checkpoint_count:
            raise ValueError('legacy continuation adoption anchor differs')
        credited={a for receipt in rounds['credits'] for a in receipt['request']['attempts']}
        spent=anchor['spent']+sum(a['id'] not in credited for a in rounds['attempts'])
        if spent>allowance:raise ValueError('continuation allowance exhausted')
        return current(state,pr,row)+allowance-spent
    if checkpoint is None:
        value = current(state, pr, row)
        if not checkpoint_count <= value <= checkpoint_count + allowance:
            raise ValueError('legacy continuation checkpoint differs')
        return checkpoint_count + allowance
    if checkpoint['count'] != checkpoint_count: raise ValueError('continuation checkpoint identity differs')
    if 'rounds' not in row: return checkpoint_count + allowance
    rounds = ledger(row); boundary = checkpoint['source']['boundary']
    if type(boundary) is not int or boundary > len(rounds['attempts']):
        raise ValueError('checkpoint attempt boundary differs')
    credited = {a for receipt in rounds['credits'] for a in receipt['request']['attempts']}
    spent = sum(a['id'] not in credited for a in rounds['attempts'][boundary:])
    if spent > allowance: raise ValueError('continuation allowance exhausted')
    # Credits before this checkpoint cannot manufacture additional new rounds.
    return current(state, pr, row) + allowance - spent


def materialize(state,pr,row):
    """Repair projection after a durable checkpoint; never overwrite third bytes."""
    checkpoint=selected(row)
    if checkpoint is None or not row['stopped'] or checkpoint['marker'] is None:return
    path=Path(state)/f'ESCALATE-{pr}'
    raw=read(path,256*1024)
    expected=None if checkpoint['prior_escalation'] is None else bytes.fromhex(checkpoint['prior_escalation'])
    target=checkpoint['marker'].encode()
    if raw==target:return
    if raw!=expected:raise ValueError('incident projection changed outside checkpoint transaction')
    from pr_lifecycle import save
    save(path,checkpoint['marker'],text=True,durable=True)


def supersede_open_policy(state, pr, row):
    """Retain genuine new open bytes as a new stop; never rewrite that policy.

    Called under the central claim mutex when checking a prior checkpoint. A
    renamed/absent handled marker and clock changes are not a new cause. This
    records a stop, not scope approval or an additional repair allowance.
    """
    previous=selected(row);observed=observations(state,pr)
    if previous is None:
        original=row.get('incident_sha256')
        if not original or not observed:return False
        if legacy_incident_matches(state, pr, original, observed):return False
        predecessor=original
    else:
        if not any(previous['observations'].get(name)!=sha for name,sha in observed.items()):return False
        predecessor=previous['id']
    captured={name:read(Path(state)/name,256*1024) for name in observed}
    if any(raw is None or hashlib.sha256(raw).hexdigest()!=observed[name] for name,raw in captured.items()):
        raise ValueError('policy incident changed during checkpoint capture')
    source=source_identity(pr,row,'policy',digest(observed));identity=digest(source)
    history=row.setdefault('checkpoints',[])
    existing=next((item for item in history if item['id']==identity),None)
    if existing is None:
        history.append(dict(id=identity,source=source,count=current(state,pr,row),
            marker=None,prior_escalation=None,observations=observed,
            captured={name:raw.hex() for name,raw in captured.items()},
            supersedes=predecessor,prior_grant=row.get('grant',''),disposition='continue-or-stop'))
    elif existing.get('observations')!=observed or existing.get('captured')!={name:raw.hex() for name,raw in captured.items()}:
        raise ValueError('policy checkpoint history differs')
    row['checkpoint']=identity;row['incident_sha256']=identity;row['stopped']=True
    return True
