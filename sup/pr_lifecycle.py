"""Per-PR repair epochs, stops and leases, serialized by the claim mutex."""
import fcntl,json,math,os,re,sys,tempfile,time,uuid
from pathlib import Path

def save(path,value):
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix='.'+path.name)
    try:
        with os.fdopen(fd,'w') as stream:json.dump(value,stream,sort_keys=True);stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
def load(state,pr):
    path=Path(state)/f'pr-lifecycle-{pr}.json'
    if path.is_symlink():raise ValueError('symlink lifecycle')
    row=json.loads(path.read_text()) if path.exists() else dict(epoch=0,count=0,signature='',regate='',stopped=False,grant='')
    if not path.exists():
        legacy=Path(state)/f'nochange-count-{pr}'
        if legacy.is_file() and not legacy.is_symlink():row['count']=int(legacy.read_text())
        real=Path(state)/f'nochange-real-{pr}'
        if real.is_file() and not real.is_symlink():row['count']=max(row['count'],int(real.read_text()))
        stops=Path(state).glob(f'ESCALATE-{pr}*')
        row['stopped']=row['count']>=2 or any(p.is_file() and not p.is_symlink() and re.search(r'\bnochange-owner\b',p.read_text()) for p in stops if re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name))
    if not isinstance(row,dict) or type(row.get('count')) is not int or type(row.get('epoch')) is not int or type(row.get('stopped')) is not bool:raise ValueError('invalid lifecycle')
    if row['stopped'] and 'incident_sha256' not in row:
        import hashlib
        incidents=sorted(hashlib.sha256(p.read_bytes()).hexdigest() for p in Path(state).glob(f'ESCALATE-{pr}*') if p.is_file() and not p.is_symlink() and re.fullmatch(r'ESCALATE-'+str(pr)+r'(?:[.-].*)?',p.name) and re.search(r'\bnochange-owner\b',p.read_text()))
        if incidents:row['incident_sha256']=hashlib.sha256('\n'.join(incidents).encode()).hexdigest()
    return row
def verified_continuation_locked(state,pr,row):
    """Resume only a fresh exact, chained PR checkpoint decision; no marker clocks."""
    path=Path(state)/f'owner-continue-{pr}'
    if not path.is_file() or path.is_symlink():return None
    try:
        if path.read_text().strip().isdecimal():
            from owner_continuation import verify_incidents
            identity=verify_incidents(state,pr)
            if identity:return row if identity==row['grant'] else apply_locked(state,pr,'continue',grant=identity)
            return None
        from plan_owner import Owner,PAIR,AFFIRM
        grant=json.loads(path.read_text());repo='Khalid9814/baloot-platform'
        checkpoint=grant['checkpoint'];allowance=grant['allowance']
        current=int((Path(state)/f'fixcount-{pr}').read_text())
        limit_path=Path(state)/'fix-round-limit';limit=int(limit_path.read_text()) if limit_path.exists() else 5
        if grant.get('operation')!='continue' or grant.get('repo')!=repo or grant.get('pr')!=pr or type(checkpoint) is not int or type(allowance) is not int or not checkpoint<=current<=checkpoint+allowance or not 1<=allowance<=limit:return None
        ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER','/home/khalid/work/codex-tasks/claude-ledger.md'))
        chain=Path(os.environ.get('OWNER_CHAIN','/home/khalid/work/codex-tasks/owner-answers.chain.tsv'))
        owner=Owner({},ledger.read_text,chain.read_text);blocks=[b for _,b in owner.blocks()];block=owner.block(grant['evidence_url']);pair=PAIR.fullmatch(block)
        incident=row.get('incident_sha256','')
        if incident and grant.get('incident_sha256')!=incident:return None
        question=f'Continue repairs for {repo} #{pr} after checkpoint={checkpoint} for {allowance} additional rounds'+(f' incident sha256={incident}' if incident else '')+'?'
        if not pair or pair[2]!=question or pair[3].strip().rstrip('.!،').lower() not in AFFIRM:return None
        import re,hashlib
        def applies(later):
            subject=later.split('Answer verbatim:',1)[0]
            if not re.search(r'#'+str(pr)+r'(?![0-9])',subject):return False
            repos=re.findall(r'([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\s+#'+str(pr)+r'(?![0-9])',subject)
            return not repos or repo in repos
        if any(applies(later) for later in blocks[blocks.index(block)+1:]):return None
        identity=hashlib.sha256(block.encode()).hexdigest()
        if identity==row['grant']:return row
        if checkpoint!=current:return None
        return apply_locked(state,pr,'continue',grant=identity)
    except (OSError,ValueError,KeyError,TypeError):return None
def apply_locked(state,pr,op,**args):
    state=Path(state);row=load(state,pr)
    if args.get('persist_migration',True) and row['stopped'] and not (state/f'pr-lifecycle-{pr}.json').exists():save(state/f'pr-lifecycle-{pr}.json',row)
    lease=args.get('lease')
    if lease is not None:
        directory=state/f'claimlock-{pr}'
        if ((directory/'holder').read_text().strip()!=f"{lease['host']} {lease['pid']}" or
            (directory/'generation').read_text().strip()!=lease['generation']):raise ValueError('stale central repair lease')
    if op=='check':
        if row['stopped'] or row['grant']:
            resumed=verified_continuation_locked(state,pr,row)
            if resumed is not None:row=resumed
            elif row['grant']:
                row['stopped']=True;save(state/f'pr-lifecycle-{pr}.json',row)
        if row['stopped']:raise ValueError('owner disposition required for this no-change repair epoch')
    elif op=='signature':row['signature']=args.get('signature','')
    elif op=='nochange':
        row['count']+=1;row['signature']=args.get('signature','');row['stopped']|=row['count']>=2
    elif op=='regate':
        sig=args.get('signature','')
        if not sig:raise ValueError('regate signature required')
        if row['regate']==sig:row['stopped']=True
        row['regate']=sig
    elif op=='stop':row['stopped']=True
    elif op=='continue':
        grant=args.get('grant','')
        if len(grant)!=64 or any(c not in '0123456789abcdef' for c in grant):raise ValueError('verified owner grant digest required')
        if grant!=row['grant']:
            row.update(epoch=row['epoch']+1,count=0,signature='',regate='',stopped=False,grant=grant)
    elif op!='state':raise ValueError('invalid lifecycle operation')
    if op not in ('check','state'):
        save(state/f'pr-lifecycle-{pr}.json',row)
        # Derived compatibility view, written only by the authoritative transaction.
        if op in ('nochange','continue'):
            path=state/f'nochange-count-{pr}';fd,tmp=tempfile.mkstemp(dir=state,prefix='.nochange-count-')
            with os.fdopen(fd,'w') as stream:stream.write(str(row['count'])+'\n');stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,path)
    return row
def transact(state,pr,op,**args):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX);return apply_locked(state,pr,op,**args)
def remote_dead(snapshot,saved,now=None):
    now=time.time() if now is None else now
    try:
        stamp=snapshot['generated'];processes=snapshot['processes']
        # Validate the ENTIRE census and saved identity before drawing any
        # absence, replacement, or reboot conclusion. Malformed is uncertain.
        if not isinstance(saved,dict) or type(saved.get('pid')) is not int or saved['pid']<=0:return False
        if not isinstance(saved.get('boot'),str) or not saved['boot']:return False
        for key in ('created','observed'):
            value=saved.get(key)
            if type(value) not in (int,float) or not math.isfinite(value) or value<=0:return False
        if snapshot.get('complete') is not True or type(stamp) not in (int,float) or not math.isfinite(stamp) or not now-90<=stamp<=now or stamp<=saved['observed']:return False
        if not isinstance(snapshot.get('boot'),str) or not snapshot['boot'] or not isinstance(processes,dict):return False
        if any(not isinstance(pid,str) or not re.fullmatch(r'[1-9][0-9]*',pid) or type(created) not in (int,float) or not math.isfinite(created) or created<=0 for pid,created in processes.items()):return False
        if snapshot['boot']!=saved['boot']:return True
        key=str(saved['pid'])
        if key not in processes:return True
        return processes[key]!=saved['created']
    except (KeyError,TypeError,ValueError):return False
def publication_retired(state,pr):
    path=Path(state)/f'publication-{pr}.json'
    if not path.exists():return True
    try:
        if path.is_symlink():return False
        record=json.loads(path.read_text());saved=record['identity']
        if record['host']=='sknana':
            snapshot=json.loads((Path(state)/'sknana-working.json').read_text())
            return remote_dead(snapshot,saved)
        if record['host']!='khalidWorks':return False
        import psutil
        boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        try:created=psutil.Process(saved['pid']).create_time()
        except psutil.NoSuchProcess:return True
        return boot!=saved['boot'] or created!=saved['created']
    except (OSError,ValueError,KeyError,TypeError):return False
if __name__=='__main__':
    try:
        state,pr,op,*rest=sys.argv[1:];kwargs={}
        if rest:kwargs['signature']=rest[0]
        if len(rest)>=4:kwargs['lease']=dict(host=rest[1],pid=int(rest[2]),generation=rest[3])
        print(json.dumps(transact(state,int(pr),op,**kwargs)))
    except (OSError,ValueError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
