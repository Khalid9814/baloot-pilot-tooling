"""Canonical JSON incident/checkpoint continuation, verified through the echoed owner chain."""
import os,re
from pathlib import Path

def verify_grant(state,pr,current,cap,incident='',repo='Khalid9814/baloot-platform'):
    """The single JSON checkpoint/incident continuation authority for all actions.

    Caller holds the stable claim mutex; verification itself has no side effects.
    """
    import json,hashlib
    from plan_owner import Owner,PAIR,AFFIRM
    state=Path(state);path=state/f'owner-continue-{pr}'
    if not incident:
        checkpoints=[p for p in state.glob(f'ESCALATE-{pr}*') if p.is_file() and not p.is_symlink() and re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name)]
        if checkpoints:incident=hashlib.sha256('\n'.join(sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in checkpoints)).encode()).hexdigest()
    if path.is_symlink():raise ValueError('symlink continuation')
    grant=json.loads(path.read_bytes())
    if not isinstance(grant,dict):raise ValueError('JSON continuation record required')
    checkpoint=grant.get('checkpoint');allowance=grant.get('allowance')
    if (grant.get('operation')!='continue' or grant.get('repo')!=repo or type(grant.get('pr')) is not int or grant['pr']!=int(pr) or
        type(checkpoint) is not int or checkpoint<0 or type(allowance) is not int or not 1<=allowance<=int(cap) or
        not checkpoint<=int(current)<=checkpoint+allowance or int((state/f'fixcount-{pr}').read_text())!=int(current)):
        raise ValueError('continuation checkpoint/repository/PR/allowance differs')
    if incident and grant.get('incident_sha256')!=incident:raise ValueError('continuation incident differs')
    ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER',os.environ.get('LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md')))
    chain=Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
    owner=Owner({},ledger.read_text,chain.read_text,state=state);blocks=[b for _,b in owner.blocks()]
    block=owner.block(grant['evidence_url'],grant.get('evidence_sha256'));pair=PAIR.fullmatch(block)
    question=f'Continue repairs for {repo} #{pr} after checkpoint={checkpoint} for {allowance} additional rounds'+(f' incident sha256={incident}' if incident else '')+'?'
    if not pair or pair[2]!=question or pair[3].strip().rstrip('.!،').lower() not in AFFIRM:raise ValueError('no positive chained continuation')
    for later in blocks[blocks.index(block)+1:]:
        subject=later.split('Answer verbatim:',1)[0]
        if not re.search(r'#'+str(pr)+r'(?![0-9])',subject):continue
        repos=re.findall(r'([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s+#'+str(pr)+r'(?![0-9])',subject)
        if not repos or repo in repos:raise ValueError('continuation superseded')
    from plan_records import utc
    from plan_owner import CHAIN
    stamp=utc(CHAIN.OWNER.match(block)[1])
    for observed in [*state.glob(f'ESCALATE-{pr}*'),state/f'nochange-real-{pr}']:
        if observed.is_file() and re.fullmatch(r'(?:ESCALATE-'+str(pr)+r'(?:[.-].*)?|nochange-real-'+str(pr)+')',observed.name) and observed.stat().st_mtime>=stamp:raise ValueError('new incident/checkpoint observation after continuation')
    return hashlib.sha256(block.encode()).hexdigest(),checkpoint+allowance
