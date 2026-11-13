"""Executing-gate manifests: complete ordered inventory and terminal evidence."""
import hashlib,json,re,sys
from pathlib import Path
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
def execution(head,base,tree,results,inventory=None):
    rows=[]
    inventory=list(inventory) if inventory is not None else [r.spec.display for r in results]
    if len(inventory)!=len(results):raise ValueError("executing inventory/result count differs")
    for i,r in enumerate(results):
        state='NOT_APPLICABLE' if r.spec.not_applicable else 'CACHED' if r.output.startswith('CACHED PASS') else 'REUSED' if r.output.startswith('REUSED:') else 'EXIT'
        rows.append(dict(index=i,planned_command=inventory[i],command=r.spec.display,state=state,reason=r.spec.not_applicable,exit_code=r.exit_code,output_sha256=hashlib.sha256((getattr(r,'full_output',None) or r.output).encode()).hexdigest()))
    return dict(schema=1,kind='execution',complete=True,head=head,base=base,tree=tree,mode='heavy',inventory=inventory,results=rows,exit_code=int(any(r.exit_code not in (0,None) for r in results)))
def seal(inner,steps,log,output,head,base,tree,mode):
    gate=json.loads(Path(inner).read_text()) if Path(inner).exists() else None
    rows=[json.loads(s) for s in Path(steps).read_text().splitlines()]
    for i,row in enumerate(rows):row['index']=i
    value=dict(schema=1,kind='publication',complete=True,head=head,base=base,tree=tree,mode=mode,inventory=[r['command'] for r in rows],results=rows,gate=gate,exit_code=0,log_sha256=hashlib.sha256(Path(log).read_bytes()).hexdigest())
    validate(value,head,mode,Path(log).read_bytes());Path(output).write_text(json.dumps(value,sort_keys=True)+'\n')
if __name__=='__main__':
    if sys.argv[1]=='step':
        path,command,code,*logs=sys.argv[2:];row=dict(command=command,state='EXIT',exit_code=int(code),output_sha256=hashlib.sha256(Path(logs[0]).read_bytes() if logs else command.encode()).hexdigest())
        with Path(path).open('a') as f:f.write(json.dumps(row)+'\n')
    elif sys.argv[1]=='seal':seal(*sys.argv[2:])
