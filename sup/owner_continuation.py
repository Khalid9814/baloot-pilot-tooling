"""Canonical JSON incident/checkpoint continuation, verified through the echoed owner chain."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os,re
from pathlib import Path

def question(repo,pr,checkpoint,allowance,incident=''):
    return f'Continue repairs for {repo} #{pr} after checkpoint={checkpoint} for {allowance} additional rounds'+(f' incident sha256={incident}' if incident else '')+'?'

def incident_digest(state,pr,incident=''):
    import hashlib
    if incident:return incident
    checkpoints=[p for p in Path(state).glob(f'ESCALATE-{pr}*') if p.is_file() and not p.is_symlink() and re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name)]
    return hashlib.sha256('\n'.join(sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in checkpoints)).encode()).hexdigest() if checkpoints else ''

def ask_stopped(state,pr):
    """Reserve one pilot request per stopped epoch/incident before delivery."""
    import hashlib,json,subprocess
    from owner_record import atomic,locked
    from pr_lifecycle import load
    state=Path(state)
    with locked(state/'.claimlock.mutex'):
        row=load(state,pr)
        if not row['stopped']:return
        current=int((state/f'fixcount-{pr}').read_text())
        cap=state/'fix-round-limit';allowance=int(cap.read_text()) if cap.exists() else 5
        if current<0 or allowance<1:raise ValueError('invalid continuation checkpoint/limit')
        incident=incident_digest(state,pr,row.get('incident_sha256',''))
        text=question('Khalid9814/baloot-platform',pr,current,allowance,incident)
        identity=hashlib.sha256(f"{row['epoch']}\n{current}\n{incident}".encode()).hexdigest()
        marker=state/f'owner-continue-ask-{pr}-{identity}.json'
        if marker.is_symlink():raise ValueError('symlink continuation request')
        key=f'CONTINUE-{pr}-C{current}-{identity}'
        if marker.exists():
            saved=json.loads(marker.read_bytes())
            if saved.get('key')!=key or saved.get('question')!=text:raise ValueError('continuation request identity differs')
            if saved.get('status')=='sent':return
            if saved.get('status') not in ('requesting','uncertain'):raise ValueError('invalid continuation request status')
        else:atomic(marker,json.dumps(dict(key=key,question=text,status='requesting')).encode())
    # Never hold the claim mutex while owner-ask acquires the Telegram mutex.
    # The outbox writes an intent before any send. Absence permits retry of the
    # SAME key; an existing intent (including an uncertain one) forbids replay.
    with locked(state/'.owner-telegram.lock'):
        outbox=state/'owner-telegram-state.json'
        if outbox.is_symlink():raise ValueError('symlink owner outbox')
        data=json.loads(outbox.read_bytes()) if outbox.exists() else dict(questions={})
        questions=data.get('questions')
        if not isinstance(questions,dict):raise ValueError('invalid owner outbox')
        queued=questions.get(hashlib.sha256(key.encode()).hexdigest())
        if queued is not None:
            if not isinstance(queued,dict) or queued.get('key')!=key or queued.get('question')!=text:
                raise ValueError('owner outbox request identity differs')
            status='sent' if queued.get('status') in ('sent','recording','answered') else 'uncertain'
            atomic(marker,json.dumps(dict(key=key,question=text,status=status)).encode())
            return
    result=subprocess.run(['bash',str(Path(__file__).resolve().parent/'owner-ask.sh'),key,text],
                          env=dict(os.environ,OWNER_APPROVAL_STATE=str(state)),capture_output=True,timeout=60)
    atomic(marker,json.dumps(dict(key=key,question=text,status='sent' if result.returncode==0 else 'uncertain')).encode())
    if result.returncode:raise ValueError('canonical continuation delivery uncertain; see owner outbox')

def verify_grant(state,pr,current,cap,incident='',repo='Khalid9814/baloot-platform',*,ledger=None,chain=None):
    """The single JSON checkpoint/incident continuation authority for all actions.

    Caller holds the stable claim mutex; verification itself has no side effects.
    """
    import json,hashlib
    from plan_owner import Owner,PAIR,AFFIRM
    state=Path(state);path=state/f'owner-continue-{pr}'
    incident=incident_digest(state,pr,incident)
    if path.is_symlink():raise ValueError('symlink continuation')
    from continuation_record import load as load_record
    grant=load_record(state,pr,repo)
    if not isinstance(grant,dict):raise ValueError('JSON continuation record required')
    checkpoint=grant.get('checkpoint');allowance=grant.get('allowance')
    if (grant.get('operation')!='continue' or grant.get('repo')!=repo or type(grant.get('pr')) is not int or grant['pr']!=int(pr) or
        type(checkpoint) is not int or checkpoint<0 or type(allowance) is not int or not 1<=allowance<=int(cap) or
        not checkpoint<=int(current)<=checkpoint+allowance or int((state/f'fixcount-{pr}').read_text())!=int(current)):
        raise ValueError('continuation checkpoint/repository/PR/allowance differs')
    if incident and grant.get('incident_sha256')!=incident:raise ValueError('continuation incident differs')
    ledger=Path(ledger or os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
    chain=Path(chain or os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    owner=Owner({},ledger.read_text,chain.read_text,state=state);blocks=[b for _,b in owner.blocks()]
    block=owner.block(grant['evidence_url'],grant.get('evidence_sha256'));pair=PAIR.fullmatch(block)
    if not pair or pair[2]!=question(repo,pr,checkpoint,allowance,incident) or pair[3].strip().rstrip('.!،').lower() not in AFFIRM:raise ValueError('no positive chained continuation')
    for later in blocks[blocks.index(block)+1:]:
        later_pair=PAIR.fullmatch(later)
        if not later_pair:continue
        # Only a later continuation decision for this repository/PR supersedes
        # this budget. A scope or workflow decision has a different authority.
        subject=re.fullmatch(r'Continue repairs for '+re.escape(repo)+r' #'+str(pr)+
            r' after checkpoint=([0-9]+) for ([1-9][0-9]*) additional rounds(?: incident sha256=([0-9a-f]{64}))?\?',later_pair[2])
        if subject:raise ValueError('continuation superseded')
    from plan_records import utc
    from plan_owner import CHAIN
    stamp=utc(CHAIN.OWNER.match(block)[1])
    for observed in [*state.glob(f'ESCALATE-{pr}*'),state/f'nochange-real-{pr}']:
        if observed.is_file() and re.fullmatch(r'(?:ESCALATE-'+str(pr)+r'(?:[.-].*)?|nochange-real-'+str(pr)+')',observed.name) and observed.stat().st_mtime>=stamp:raise ValueError('new incident/checkpoint observation after continuation')
    return hashlib.sha256(block.encode()).hexdigest(),checkpoint+allowance

if __name__=='__main__':
    import sys
    try:ask_stopped(sys.argv[1],int(sys.argv[2]))
    except (OSError,ValueError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
