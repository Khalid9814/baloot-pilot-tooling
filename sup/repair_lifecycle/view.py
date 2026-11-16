"""Diagnostic projection of central receipts; never authorization from a replica."""
from .rounds import current, ledger
from .checkpoints import selected


def describe(state,pr):
    from pr_lifecycle import load
    row=load(state,pr); checkpoint=selected(row)
    count=current(state,pr,row)
    result=dict(count=count,stopped=row['stopped'],split=bool(row['stopped'] and checkpoint and checkpoint['disposition']=='split'),
                checkpoint=None if checkpoint is None else checkpoint['id'],spent_since_grant=None)
    if 'rounds' in row:
        rounds=ledger(row);credited={a for item in rounds['credits'] for a in item['request']['attempts']}
        grant=next((c for c in row.get('checkpoints',[]) if c['id']==row.get('grant_checkpoint')),None)
        if grant is not None:
            result['spent_since_grant']=sum(a['id'] not in credited for a in rounds['attempts'][grant['source']['boundary']:])
        elif row.get('grant'):
            result['spent_since_grant']=rounds['adoption']['legacy_anchor']['spent']+sum(a['id'] not in credited for a in rounds['attempts'])
    return result
