"""One advisory entry into the same reserved, load-gated prep remedy policy."""
import json
import re
import subprocess
import sys
from pathlib import Path


def command(args, root):
    if args.plan_next_command_json:
        value=json.loads(args.plan_next_command_json)
        if not isinstance(value,list) or not value or any(not isinstance(v,str) for v in value):
            raise ValueError('plan-next command must be a nonempty argv')
        return value
    from agreement_producer_parts.input_context import chooser_arguments
    return [sys.executable,str(Path(root)/'sup/plan-next.py'),'choose','--agreement-report',
            '--plan',str(args.plan),'--state',str(args.state),'--repo',str(args.repo),
            '--completions',str(args.completions),'--agreements',str(args.agreements),*chooser_arguments(args)]


def scheduled(args, root):
    from agreement_eligibility import eligible
    from agreement_producer import observe_wait
    from plan_overlays import load_effective
    from plan_remedy import tick
    from agreement_producer_parts.input_context import options
    plan=load_effective(args.plan,args.state,args.repo,args.completions,context=options(args))
    by_id={s['slice_id']:s for s in plan['slices']}
    result=subprocess.run(command(args,root),capture_output=True,text=True,timeout=180)
    if result.returncode not in (0,1):
        raise ValueError('scheduled chooser failed rc='+str(result.returncode)+': '+result.stdout+result.stderr)
    report=json.loads(result.stdout)
    if not isinstance(report,dict):raise ValueError('scheduled chooser report must be one object: '+result.stdout+result.stderr)
    if report.get('result') not in ('ADMIT','PACKET_REQUEST','NONE','AGREEMENT_REPORT'):
        raise ValueError('scheduled chooser is not executable: '+json.dumps(report,sort_keys=True))
    observe_wait(args.state,report)
    # Scan all eligible requests, including past blocked early rows. tick runs
    # at most one remedy and owns the host/load/reservation/input/retry policy.
    window=sorted(report.get('ready',[])+report.get('packet_requests',[]),
                  key=lambda row:by_id[row['slice_id']]['order'])
    requests=[r for r in window if r.get('request')=='SCOPE_MEASUREMENT' or eligible(r,by_id[r['slice_id']],args.state)]
    args.root=Path(root)
    return tick(dict(report,result='PACKET_REQUEST',packet_requests=requests),args)


def owner_selection(previous, signature, agreements, sid, owner):
    """Recheck verified owner evidence before retaining a same-input wait."""
    if previous.get('signature')!=signature or previous.get('status')!='owner-decision':
        return None
    import agreement_debate as debate
    if not previous.get('directory'):return None  # legacy unknown outcome remains held
    directory=Path(previous['directory'])
    expected=Path(agreements)/'.rounds'/sid
    if (directory.parent!=expected or directory.is_symlink() or
            not re.fullmatch(r'round-[0-9a-f]{32}',directory.name)):
        raise ValueError('unsafe pending owner selection directory')
    return debate.selection(owner,sid,directory)


def producer_options(args):
    """Retain explicit CLI adapters when the scheduler enters the child process."""
    result=[]
    for name in ('config','scope_config','scope_proof_catalog','codex_model','claude_model','position_command_json',
                 'review_command_json','publish_command_json','comment_command_json',
                 'dry_run_command_json','plan_next_command_json'):
        value=getattr(args,name,None)
        if value is not None:result+=['--'+name.replace('_','-'),str(value)]
    return result
