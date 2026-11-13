"""GitHub OPEN/CLOSED plus the pilot's actual blocked labels for lock recovery."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
def pr_state(row):
    state=row.get('state','').upper()
    if row.get('merged_at'):return 'MERGED'
    if state!='OPEN':return state
    labels={x['name'] if isinstance(x,dict) else x for x in row.get('labels',[])}
    if 'autopilot:escalated' in labels:return 'HARD_LIMIT_REACHED'
    if labels & {'autopilot:hold','autopilot:blocked'}:return 'BLOCKED'
    return 'OPEN'
