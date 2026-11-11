"""GitHub OPEN/CLOSED plus the pilot's actual blocked labels for lock recovery."""
def pr_state(row):
    state=row.get('state','').upper()
    if row.get('merged_at'):return 'MERGED'
    if state!='OPEN':return state
    labels={x['name'] if isinstance(x,dict) else x for x in row.get('labels',[])}
    if 'autopilot:escalated' in labels:return 'HARD_LIMIT_REACHED'
    if labels & {'autopilot:hold','autopilot:blocked'}:return 'BLOCKED'
    return 'OPEN'
