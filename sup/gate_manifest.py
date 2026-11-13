"""Pure executing-gate validation, captured in the audit replay code inventory.

The standalone devtools emitter carries the same pure policy. Regression tests
compare its AST and constants so producer and consumer cannot drift silently.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import hashlib
import re

HEX=re.compile('[0-9a-f]{40}');DIGEST=re.compile('[0-9a-f]{64}')
def validate(value,head=None,mode=None,log=None):
    if not isinstance(value,dict) or value.get('schema')!=1 or value.get('complete') is not True:raise ValueError('incomplete executing gate manifest')
    if not all(isinstance(value.get(k),str) and HEX.fullmatch(value[k]) for k in ('head','base','tree')):raise ValueError('invalid executing gate identity')
    if head is not None and value['head']!=head:raise ValueError('gate manifest head differs')
    if mode is not None and value.get('mode')!=mode:raise ValueError('gate manifest mode differs')
    inventory=value.get('inventory');results=value.get('results')
    if not isinstance(inventory,list) or not inventory or not isinstance(results,list) or len(inventory)!=len(results):raise ValueError('gate command inventory incomplete')
    for i,(command,result) in enumerate(zip(inventory,results)):
        if not isinstance(command,str) or not command or not isinstance(result,dict) or result.get('index')!=i or result.get('planned_command',result.get('command'))!=command:raise ValueError('gate command result mismatch')
        if result.get('state') not in ('EXIT','NOT_APPLICABLE','CACHED','REUSED') or type(result.get('exit_code')) is not int or result['exit_code']!=0:raise ValueError('gate command did not pass')
        if result['state']=='NOT_APPLICABLE' and (not isinstance(result.get('reason'),str) or not result['reason']):raise ValueError('gate applicability reason absent')
        if not isinstance(result.get('output_sha256'),str) or not DIGEST.fullmatch(result['output_sha256']):raise ValueError('gate command output digest missing')
    if type(value.get('exit_code')) is not int or value['exit_code']!=0:raise ValueError('executing gate failed')
    if log is not None and value.get('log_sha256')!=hashlib.sha256(log).hexdigest():raise ValueError('gate log differs from manifest')
    if value.get('kind')=='publication':
        child=value.get('gate')
        if value.get('mode') in ('heavy','post-merge-main'):
            validate(child,head=value['head'],mode='heavy')
            if child['base']!=value['base'] or child['tree']!=value['tree']:raise ValueError('outer and executing gate identities differ')
    elif value.get('kind')!='execution':raise ValueError('unknown gate manifest kind')
    return value
