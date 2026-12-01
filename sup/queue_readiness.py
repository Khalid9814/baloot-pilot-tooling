"""Read-only complete queue admission observation shared by prep and digest."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse,errno,json,os,re,stat,subprocess,sys,time
from pathlib import Path
from task_terminal import problem
SUP=Path(__file__).resolve().parent
REPO='Khalid9814/baloot-platform'

def evaluate(packet,state,facts):
    packet=Path(packet);state=Path(state);text=facts.get('packet_text',packet.read_text())
    from task_custody import code
    sid=code(text);reasons=[]
    lease_path=state/'task-leases'/(sid+'.json')
    try:
        from task_custody import record
        captured=record(lease_path,optional=True)
        if captured is not None:
            lease=captured[1]
        else:
            lease=None
    except (OSError,ValueError,KeyError,TypeError):
        reasons.append('task custody unavailable')
        lease=None
    if lease is not None:
        try:
            own=(facts.get('own_task_generation')==lease.get('generation') and type(facts.get('own_task_pid')) is int and facts['own_task_pid']==lease.get('identity',{}).get('pid'))
            revised=lease.get('phase')=='terminal-held' and problem(state,packet.read_bytes()) is None
            if not own and not revised and (lease.get('phase') not in ('released','recovered') or lease.get('terminal')=='merged'):reasons.append('task already has custody or bound PR')
        except (OSError,ValueError,KeyError,TypeError):
            reasons.append('task custody unavailable')
    terminal=problem(state,packet.read_bytes())
    if terminal:reasons.append(terminal)
    def values(name):return re.findall(r'^'+name+r': *([^\r\n]*)$',text,re.M)
    opened=facts.get('open_prs')
    if not isinstance(opened,list) or len(opened)>=200:reasons.append('active task census unavailable')
    elif any('('+sid+')' in p.get('title','') or re.search(r'^TASK_CODE: *'+re.escape(sid)+r' *$',p.get('body') or '',re.M) for p in opened):reasons.append('task already open')
    family=facts.get('family','')
    if family:
        if not sid.startswith(family) or any('('+family in p.get('title','') for p in opened or []):reasons.append('dedicated family busy or mismatched')
    elif any(sid.startswith(prefix) for prefix in facts.get('dedicated',[])):reasons.append('reserved dedicated family')
    if facts.get('paused') and not family and not re.match(r'0[01]-',facts.get('source_name',packet.name)):reasons.append('new work paused')
    for n in ' '.join(values('GATE-MERGED')).split():
        if not n.isdecimal() or facts.get('pr_states',{}).get(n) != 'MERGED':reasons.append('waiting PR '+n)
    for dep in ' '.join(values('GATE-TASK-MERGED')).split():
        if not any('('+dep+')' in p.get('title','') for p in facts.get('merged_prs',[])):reasons.append('waiting task '+dep)
    for a1 in ' '.join(values('GATE-A1-DONE')).split():
        if not re.fullmatch('A1-[0-9]+',a1) or not re.search(r'^\| '+re.escape(a1)+r' \| DONE \|',facts.get('a1_status',''),re.M):reasons.append('waiting '+a1)
    if re.match(r'^#? *A1-[0-9]+',text) and facts.get('a1_count',0)>=facts.get('a1_cap',4):reasons.append('A1 capacity')
    follow=re.search(r'FOLLOWUP from cloud review of PR #([0-9]+)|FOLLOWUP-([0-9]+)|followup-pr([0-9]+)-',text+'\n'+packet.name)
    if follow:
        n=next(g for g in follow.groups() if g)
        if facts.get('followup_busy') or any('FOLLOWUP-'+n in p.get('title','') for p in opened or []):reasons.append('followup already active')
    for key in ('receipt','verifier','overlap'):
        if facts.get(key) is not True:reasons.append(key+' unavailable or held')
    return dict(task_code=sid,ready=not reasons,reasons=reasons)

def run(args,cwd=None):
    r=subprocess.run(args,cwd=cwd,capture_output=True,text=True,timeout=120)
    if r.returncode:raise ValueError('queue observation failed: '+r.stderr[:200])
    return r.stdout

def observe(packet,state,family='',source_name=None):
    from plan_inputs import queue_scope, packet_text
    packet=Path(packet);state=Path(state);text=packet_text(packet)
    if text.startswith('PILOT_RETRY:') or '\nPILOT_RETRY:' in text:
        # CLI verifies the existing envelope; no new envelope is issued.
        text=run([sys.executable,str(SUP/'packet_retry.py'),'effective',str(state),str(packet)])
    paths, quarantine=queue_scope(state,packet,text)
    if quarantine:
        return dict(task_code=__import__('task_custody').code(text),ready=False,
                    reasons=['quarantined packet '+str(packet)+': '+quarantine['reason']])
    sid=__import__('task_custody').code(text)
    def gh(*args):return run(['gh',*args,'-R',REPO])
    opened=json.loads(gh('pr','list','--state','open','--limit','200','--json','title,body,headRefName'))
    if not isinstance(opened,list) or any(not isinstance(p,dict) for p in opened):raise ValueError('malformed open census')
    prs={n:gh('pr','view',n,'--json','state','--jq','.state').strip() for n in re.findall(r'^GATE-MERGED: *([^\n]*)',text,re.M) for n in n.split()}
    deps=re.findall(r'^GATE-TASK-MERGED: *([^\n]*)',text,re.M)
    merged=[]
    for dep in ' '.join(deps).split():
        rows=json.loads(gh('pr','list','--state','merged','--search',dep+' in:title','--limit','20','--json','title'))
        if not isinstance(rows,list) or any(not isinstance(r,dict) or not isinstance(r.get('title'),str) for r in rows):raise ValueError('malformed merged task census')
        merged.extend(rows)
    a1=run(['gh','api',f'repos/{REPO}/contents/docs/architecture/A1_STATUS.md?ref=main','--jq','.content']) if 'GATE-A1-DONE:' in text else ''
    if a1:a1=__import__('base64').b64decode(a1).decode()
    h=run(['bash',str(SUP/'packet-hash.sh'),str(packet)]).strip()
    from packet_receipt import problem as receipt_problem
    # Retry observations are additive; the receipt binds the original packet.
    original=run([sys.executable,str(SUP/'packet_retry.py'),'original',str(state),str(packet)])
    receipt_error=receipt_problem(state,h,original)
    receipt_ok=receipt_error is None
    verifier=subprocess.run([sys.executable,str(SUP/'verifier-slice-check.py'),str(packet)],capture_output=True,timeout=120).returncode==0
    overlap=False
    if paths:
        tool=Path(os.environ.get('CODEX_TASKS_DEVTOOLS','/home/khalid/work/codex-tasks/devtools'))/'overlapcheck.py'
        result=subprocess.run([sys.executable,str(tool),'--self-task',sid,*paths],cwd=os.environ.get('PILOT_REPO','/home/khalid/work/baloot-platform'),capture_output=True,text=True,timeout=120)
        overlap=result.returncode==0 and len(re.findall('^RESULT:',result.stdout,re.M))==1 and bool(re.search(r'^RESULT: CLEAR(?: |$)',result.stdout,re.M))
    def read_entries(directory_fd,names):
        values=[]
        for name in names:
            try:fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory_fd)
            except OSError as error:
                if error.errno in (errno.ENOENT,errno.ELOOP):continue
                raise ValueError('claim census unavailable: '+str(error)) from error
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):continue
                with os.fdopen(fd,'rb') as source:
                    fd=-1
                    data=source.read(1024 * 1024 + 1)
                if len(data)>1024 * 1024:
                    raise ValueError('claim census unavailable: claim entry exceeds byte limit')
                values.append(data.decode('utf-8'))
            except (OSError,UnicodeError) as error:
                raise ValueError('claim census unavailable: '+str(error)) from error
            finally:
                if fd>=0:os.close(fd)
        return values
    state_fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY)
    try:
        try:claims_fd=os.open('claims',os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=state_fd)
        except OSError as error:
            if error.errno==errno.ENOENT:claims=[]
            else:raise ValueError('claim census unavailable: '+str(error)) from error
        else:
            try:
                names=[entry.name for entry in os.scandir(claims_fd)
                       if entry.name!='slot'+os.environ.get('SLOT','')]
                claims=read_entries(claims_fd,names)
            except OSError as error:raise ValueError('claim census unavailable: '+str(error)) from error
            finally:os.close(claims_fd)
        dedicated_names=[entry.name for entry in os.scandir(state_fd)
                         if entry.name.startswith('dedicated-slot-')]
        dedicated=[value.strip() for value in read_entries(state_fd,dedicated_names)]
    finally:os.close(state_fd)
    pause=state/'pause-new-prs'
    follow=re.search(r'FOLLOWUP from cloud review of PR #([0-9]+)|FOLLOWUP-([0-9]+)|followup-pr([0-9]+)-',text+'\n'+packet.name)
    source=next((g for g in follow.groups() if g),None) if follow else None
    own_generation=None;own_pid=None
    if os.environ.get('TASK_OWNER_PID','').isdecimal() and os.environ.get('SLOT','').isdecimal():
        from task_custody import record
        slot=state/('task-lease-slot'+os.environ['SLOT']+'.json')
        captured=record(slot,optional=True)
        if captured is not None:
            lease=captured[1]
            own_pid=int(os.environ['TASK_OWNER_PID'])
            if lease.get('identity',{}).get('pid')==own_pid:own_generation=lease.get('generation')
    facts=dict(own_task_generation=own_generation,own_task_pid=own_pid,packet_text=text,open_prs=opened,pr_states=prs,merged_prs=merged,a1_status=a1,dedicated=dedicated,family=family,
        source_name=source_name or packet.name,paused=pause.exists() and time.time()-pause.stat().st_mtime<21600,
        a1_count=sum(bool(re.search(r'\bA1-[0-9]+',p.get('title',''))) for p in opened)+sum(bool(re.search(r'\bA1-[0-9]+',c)) for c in claims),
        a1_cap=int(os.environ.get('A1_CAP','4')),followup_busy=bool(source and any(re.search(r'FOLLOWUP from cloud review of PR #'+source+r'\b|FOLLOWUP-'+source+r'\b|findings from PR #'+source+r'\b',c) for c in claims)),receipt=receipt_ok,verifier=verifier,overlap=overlap)
    result=evaluate(packet,state,facts)
    if receipt_error:result['reasons'].append('receipt: '+receipt_error)
    return result

def main():
    ap=argparse.ArgumentParser();ap.add_argument('packet');ap.add_argument('state');ap.add_argument('--family',default='');ap.add_argument('--source-name');a=ap.parse_args()
    try:row=observe(a.packet,a.state,a.family,a.source_name);print(json.dumps(row));return 0 if row['ready'] else 1
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as error:print(json.dumps(dict(ready=False,reasons=[str(error)])));return 2
if __name__=='__main__':sys.exit(main())
