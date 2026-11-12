"""Required contexts retain integration bindings through every consumer."""
import json

def context(requirement):return requirement if isinstance(requirement,str) else requirement['context']
def matches(row,requirement):
    name=context(requirement)
    if not (row[0]==name or row[0].endswith(' / '+name)):return False
    integration=requirement.get('integration_id') if isinstance(requirement,dict) else None
    if integration is None:return True
    try:
        meta=json.loads(row[4])
        return meta.get('app_id')==integration and type(meta.get('check_id',meta.get('job_id'))) is int
    except (IndexError,ValueError,TypeError):return False

def valid(required):
    return isinstance(required,list) and bool(required) and all(isinstance(r,str) and bool(r) or isinstance(r,dict) and isinstance(r.get('context'),str) and bool(r['context']) and (r.get('integration_id') is None or type(r['integration_id']) is int and r['integration_id']>0) for r in required)
