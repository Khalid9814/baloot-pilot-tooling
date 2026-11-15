"""Authenticated packet scope before automatic regeneration/commit/publication."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import json,os,subprocess,sys
from pathlib import Path

def git(repo,*args,resource_fds=()):return subprocess.run(['git','-C',str(repo),*args],capture_output=True,check=True,pass_fds=resource_fds).stdout

def stage(repo,paths,*,resource_fds=()):
    paths=set(paths)
    from plan_scope_resolution import concrete
    if not concrete(sorted(paths)):raise ValueError('exact authenticated scope required')
    changed=set(filter(None,git(repo,'diff','--name-only','-z',resource_fds=resource_fds).decode().split('\0')))|set(filter(None,git(repo,'ls-files','--others','--exclude-standard','-z',resource_fds=resource_fds).decode().split('\0')))
    indexed=set(filter(None,git(repo,'diff','--cached','--name-only','-z',resource_fds=resource_fds).decode().split('\0')))
    for path in indexed-paths:
        # Main's existing content may enter the merge outside this PR's scope;
        # any generated/indexed deviation from that exact content needs scope.
        check=subprocess.run(['git','-C',str(repo),'diff','--cached','--quiet','origin/main','--',path],capture_output=True,pass_fds=resource_fds)
        if check.returncode:raise ValueError('indexed generated output outside agreed scope: '+path)
    unexpected=changed-paths
    if unexpected:raise ValueError('generated paths outside agreed scope: '+', '.join(sorted(unexpected)))
    if changed:git(repo,'add','-A','--',*sorted(changed),resource_fds=resource_fds)

def scope(state,repo,pr):
    from plan_evidence import Provider
    from packet_agreement import document
    from plan_agreement import check
    from plan_records import sha
    from nochange_preflight import packet_paths
    import re
    provider=Provider({'slices':[]},state,repo,[],[]);item=provider.pr(pr)
    body_codes=re.findall(r'^TASK_CODE: *`?([A-Za-z0-9][A-Za-z0-9._-]*)`? *$',item.get('body',''),re.M)
    codes=body_codes or re.findall(r'\(([A-Za-z0-9][A-Za-z0-9._-]*)\)',item.get('title',''))
    if len(set(codes))!=1:raise ValueError('one retained task identity required for integration')
    sid=codes[0]
    directory=provider.agreement_directory()/sid
    metadata,_=document(directory/'agreement.md')
    inputs,_=document(directory/'inputs.md')
    digest=metadata.get('packet_sha256')
    if metadata.get('slice_id')!=sid:raise ValueError('agreement task identity differs')
    candidates=[provider.state/'plan-packets'/f'{sid}.md',*provider.queue_inventory()]
    packet=next((path for path in candidates if sha(provider.file(path,missing=b''))==digest),None)
    if packet is None:raise ValueError('authenticated retained packet unavailable')
    comparison,_=document(directory/'comparison.md')
    if comparison.get('debate_sha256') is not None or (directory/'debate.json').exists():
        from plan_overlays import load_effective, bind_sources
        from plan_evidence import TASKS
        tasks=Path(os.environ.get('PILOT_EVIDENCE_TASKS',str(TASKS)))
        plan_path=Path(os.environ.get('PILOT_PLAN',str(tasks/'master-plan.json')))
        plan=load_effective(plan_path,provider.state,provider.repo,tasks/'plan-completions.tsv')
        matches=[s for s in plan['slices'] if s['slice_id']==sid]
        if len(matches)!=1:raise ValueError('one effective plan slice required for debate integration')
        provider.plan=plan
        provider.owner.plan=plan
        bind_sources(provider,plan_path,tasks/'plan-completions.tsv')
        intent=matches[0]
    else:
        intent=dict(slice_id=sid,packet_state='TO_WRITE',legacy_agreement=True)
    # Replay authenticates scope without activating merge-record enforcement.
    result=check(provider,intent,packet,inputs['base'])
    if result['packet_sha256']!=digest:raise ValueError('agreed packet bytes differ')
    paths=packet_paths(provider.file(packet).decode())
    from plan_scope_resolution import concrete
    if not concrete(paths):raise ValueError('agreed integration scope must be exact paths')
    return paths
if __name__=='__main__':
    try:
        op,*args=sys.argv[1:]
        if op=='load':print(json.dumps(scope(args[0],args[1],int(args[2]))))
        elif op=='stage':stage(args[0],json.loads(args[1]))
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as e:print(str(e),file=sys.stderr);sys.exit(1)
