"""Durable owner-request lifecycle. Pure clock/readiness decisions, kernel flock.

No approval is created here and no owner answer is written. `reserve` is called
only after readiness was established, immediately before publishing the question.
The same reservation file governs github, owner-merge and ruleset requests.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import re
import os
from pathlib import Path
import tempfile
import time
import subprocess
from merge_slot import askable, ready, ordered

TTL=12*3600
KINDS={'GITHUB-APPROVAL','MERGE-APPROVAL','OWN-RULESET-PRE'}
RETRYABLE={'12h expired','head behind main, red or review no longer PASS','exact .github diff changed'}


class MalformedDelivery(ValueError):
    def __init__(self,message,data):
        super().__init__(message);self.data=data


class Requests:
    def __init__(self,state,now):
        self.root=Path(state);self.now=now;self.path=self.root/'owner-request.json'

    @contextmanager
    def transaction(self):
        self.root.mkdir(parents=True,exist_ok=True)
        with (self.root/'.owner-request.lock').open('a') as f:
            fcntl.flock(f,fcntl.LOCK_EX)
            yield

    def load(self):
        def invalid(message,data=None):
            (self.root/'enforcement-question-alert.json').write_text(json.dumps(dict(
                severity='CRIT',reason='malformed owner request state: '+message))+'\n')
            if data is not None:raise MalformedDelivery(message,data)
            raise ValueError('malformed owner request state: '+message)
        if self.path.is_symlink():invalid('symlinked request state')
        if not self.path.exists():return dict(active=None,retired=[],ruleset_next=None)
        try:r=json.loads(self.path.read_text())
        except (ValueError,OSError) as exc:invalid(str(exc))
        if not isinstance(r,dict) or set(r)!={'active','retired','ruleset_next'} or not isinstance(r['retired'],list):
            invalid('unreadable request state')
        for request in [r['active'],r['ruleset_next'],*r['retired']]:
            if request is not None and (not isinstance(request,dict) or not {'kind','pr','head','requested'}<=request.keys() or
                not isinstance(request['kind'],str) or request['kind'] not in KINDS or type(request['pr'])!=int or request['pr']<=0 or
                not isinstance(request['head'],str) or not re.fullmatch('[0-9a-f]{40}',request['head']) or
                type(request['requested']) not in (float,int) or not math.isfinite(request['requested']) or request['requested']>self.now):
                invalid('invalid reservation')
        for retired in r['retired']:
            if (retired is None or not isinstance(retired.get('reason'),str) or
                type(retired.get('ended')) not in (int,float) or not math.isfinite(retired['ended']) or
                not retired['requested']<=retired['ended']<=self.now or
                ('invalidates_ruleset' in retired and type(retired['invalidates_ruleset'])!=bool)):
                invalid('invalid retirement receipt')
        for request in [r['active'],r['ruleset_next'],*r['retired']]:
            if request is None:continue
            if 'attempt' in request and (type(request['attempt'])!=int or request['attempt']<1):
                invalid('invalid request attempt')
            if 'delivery' not in request:continue
            d=request['delivery']
            if (not isinstance(d,dict) or not {'outbox','block','key','wake','marker','attempts','next_retry','woken'}<=d.keys() or
                any(not isinstance(d.get(k),str) or not d[k] for k in ('outbox','block','key')) or
                not isinstance(d.get('wake'),list) or not d['wake'] or any(not isinstance(x,str) or not x for x in d['wake']) or
                (d.get('marker') is not None and not isinstance(d['marker'],str)) or
                type(d.get('attempts'))!=int or d['attempts']<0 or type(d.get('next_retry')) not in (int,float) or
                not math.isfinite(d['next_retry']) or d['next_retry']<0 or type(d.get('woken'))!=bool):
                # Malformed delivery cannot prove that no question was published.
                invalid('invalid delivery receipt',r if request is r['active'] else None)
        return r

    def save(self,data):
        fd,tmp=tempfile.mkstemp(prefix='.request-',dir=self.root)
        try:
            with os.fdopen(fd,'w') as f:
                json.dump(data,f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)

    def valid_execution(self,execution,data=None):
        if not execution:return None
        data=self.load() if data is None else data
        invalid=[r for r in data['retired'] if r['kind']=='OWN-RULESET-PRE' and r['pr']==execution.get('pr') and
                 r['head']==execution.get('head') and (r.get('invalidates_ruleset') is True or 're-request' in r.get('reason',''))]
        if any(execution.get('recorded_at',0)<=r['ended'] for r in invalid):return None
        return execution

    def current_execution(self,rows,execution,data=None):
        if not execution:return None
        row=next((r for r in rows if r['number']==execution.get('pr') and r['head']==execution.get('head')),None)
        if row is None or not ready(row):return None
        return self.valid_execution(execution,data)

    def retire(self,data,current,reason,invalidates_ruleset=False):
        data['retired'].append(dict(current,reason=reason,ended=self.now,
                                    invalidates_ruleset=invalidates_ruleset))
        data['active']=None
        # The existing github asker consults this marker before reaching reserve.
        # Clearing only transient attempts lets it revalidate the unchanged head.
        if current['kind']=='GITHUB-APPROVAL' and reason in RETRYABLE:
            (self.root/'github-asked'/f"{current['pr']}-{current['head']}").unlink(missing_ok=True)

    def expire(self,data):
        current=data['active']
        if current and self.now-current['requested']>=TTL:
            self.retire(data,current,'12h expired',current['kind']=='OWN-RULESET-PRE')
            return True
        return False

    def refresh(self,data,rows,ruleset_execution=None):
        ruleset_execution=self.current_execution(rows,ruleset_execution,data)
        current=data['active']
        if current:
            row=next((r for r in rows if r['number']==current['pr']),None)
            elapsed=self.now-current['requested']
            reason=None
            if elapsed>=TTL:reason='12h expired; re-request' if current['kind']=='OWN-RULESET-PRE' else '12h expired'
            elif (current['kind']=='OWN-RULESET-PRE' and ruleset_execution and
                  ruleset_execution.get('head')==current['head'] and ruleset_execution.get('pr')==current['pr']):
                data['ruleset_next']=dict(current)
                reason='ruleset executed; named B3B head next'
            elif row is None or row.get('state') in ('MERGED','CLOSED'):reason='merged/closed'
            elif row['head']!=current['head']:reason='head changed'
            elif row.get('collection_error'):pass  # unreadable evidence keeps the pause
            elif (current['kind']=='GITHUB-APPROVAL' and current.get('diff') and
                  row.get('diff')!=current['diff']):reason='exact .github diff changed'
            elif not ready(row):reason='head behind main, red or review no longer PASS'
            elif current['kind']=='GITHUB-APPROVAL' and row.get('approved'):reason='answered'
            if reason:
                self.retire(data,current,reason,current['kind']=='OWN-RULESET-PRE' and reason!='ruleset executed; named B3B head next')
        nxt=data['ruleset_next']
        if nxt:
            row=next((r for r in rows if r['number']==nxt['pr']),None)
            if row is None or row.get('state')=='MERGED':data['ruleset_next']=None
            elif row.get('collection_error') and self.now-nxt['requested']<TTL:pass
            elif row['head']!=nxt['head'] or not ready(row) or self.now-nxt['requested']>=TTL:
                data['retired'].append(dict(nxt,reason='ruleset successor changed/unready/12h expired; re-request new ready head',ended=self.now,invalidates_ruleset=True))
                data['ruleset_next']=None
        return data

    def reserve(self,row,kind,rows,ruleset_execution=None,recollect=None,publish=None,revalidate=None):
        # Lock order is merge transaction -> request transaction. Decision/guard
        # already run inside baloot's merge transaction and take only request lock.
        self.root.mkdir(parents=True,exist_ok=True)
        # Full scans never hold the merge lock. Only this target's freshness is
        # revalidated inside the short publication transaction.
        snapshot=self.publication_snapshot()
        if recollect is not None:rows,ruleset_execution=recollect()
        current=next((r for r in rows if r['number']==row['number'] and r['head']==row['head']),None)
        if current is None:raise ValueError('request head changed while waiting for merge lock')
        row=current
        with (self.root.parent/'.baloot.lock').open('a') as lock:
            deadline=time.monotonic()+2
            while True:
                try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()>=deadline:raise ValueError('slot busy; owner question deferred to next watchdog tick')
                    time.sleep(.05)
            if snapshot!=self.publication_snapshot():
                raise ValueError('owner request/approval state changed during scan; retry next tick')
            if revalidate is not None:
                current=revalidate()
                if current['number']!=row['number'] or current['head']!=row['head']:
                    raise ValueError('request head changed while waiting for merge lock')
                row=current
                rows=[row if r['number']==row['number'] else r for r in rows]
            result=self._reserve(row,kind,rows,ruleset_execution)
            # Reservation, durable outbox publication and wake scheduling precede
            # any competing guard/PUT. A durable delivery retries independently.
            if publish is not None:
                try:publish(result)
                except (OSError,ValueError,subprocess.SubprocessError):
                    with self.transaction():
                        data=self.load()
                        if data['active']==result:
                            # Nothing durable was published. Permit the next tick to retry.
                            data['active']=None;self.save(data)
                    raise
            return result

    def publication_snapshot(self):
        # Approval recorders and the slot use the merge lock. A changed local
        # epoch invalidates a scan without requiring a full scan under that lock.
        paths=[self.path,*sorted(self.root.glob('owner-approved-github-*'))]
        return [(p.name,p.read_bytes() if p.exists() else None) for p in paths]

    def _reserve(self,row,kind,rows,ruleset_execution=None):
        if kind not in KINDS:raise ValueError('unknown owner request kind')
        if kind=='OWN-RULESET-PRE':
            if row.get('task_code')!='CI-READY-2-P1B3B' or not ready(row):
                raise ValueError('ruleset question needs up-to-date green reviewed B3B')
        elif not askable(row,kind):raise ValueError('owner request is not ready on this exact head')
        with self.transaction():
            data=self.refresh(self.load(),rows,ruleset_execution)
            if row.get('task_code')=='CI-READY-2-P1B3B' and kind=='GITHUB-APPROVAL':
                execution=self.current_execution(rows,ruleset_execution,data)
                if not execution or execution.get('pr')!=row['number'] or execution.get('head')!=row['head']:
                    self.save(data)
                    raise ValueError('ruleset execution expired or belongs to another head; re-request')
            successor=data['ruleset_next']
            successor_approval=(successor and kind=='GITHUB-APPROVAL' and successor['pr']==row['number'] and successor['head']==row['head'])
            if data['active'] or (successor and not successor_approval):
                raise ValueError('another owner request/pause is outstanding')
            if any(r.get('github') and r.get('approved') for r in ordered(rows)):
                raise ValueError('approved .github winner must merge before the next request')
            if kind!='OWN-RULESET-PRE' and any(r['kind']==kind and r['pr']==row['number'] and r['head']==row['head'] and
                (kind!='GITHUB-APPROVAL' or not r.get('diff') or r['diff']==row.get('diff')) and r.get('reason') not in
                RETRYABLE for r in data['retired']):
                raise ValueError('retired request needs a new up-to-date green head')
            attempt=1+sum(r['kind']==kind and r['pr']==row['number'] and r['head']==row['head'] for r in data['retired'])
            data['active']=dict(kind=kind,pr=row['number'],head=row['head'],requested=self.now,attempt=attempt)
            if kind=='GITHUB-APPROVAL' and row.get('diff'):
                data['active']['diff']=row['diff']
            self.save(data)
            return data['active']

    def decision(self,rows,ruleset_execution=None):
        with self.transaction():
            data=self.refresh(self.load(),rows,ruleset_execution);self.save(data)
        # One precedence order: ruleset pause, owner-merge pause, ruleset successor,
        # then the scheduler's github priority. A pending github answer uses no slot.
        active=data['active']
        if active and active['kind'] in ('OWN-RULESET-PRE','MERGE-APPROVAL'):
            return dict(pause=active['kind'],next=None)
        if data['ruleset_next']:return dict(pause=None,next=data['ruleset_next']['pr'])
        return dict(pause=None,next=None)


def conditional_dependencies(slice_, answer):
    """Only an (a) yes to the named confirm point drops its exact edge."""
    deps=list(slice_.get('depends_on') or [])
    import re
    for edge in slice_.get('conditional_edges') or []:
        m=re.fullmatch(r'(OWN-[A-Z0-9-]+) \(([0-9]+)\) answered yes \(owner_evidence \(a\)\); kept on no or while unanswered',edge['dropped_when'])
        if not m:raise ValueError('unrecognized conditional-edge contract')
        record=answer(m[1],int(m[2]))
        if record and record.get('class')=='a' and record.get('answer')=='yes' and edge['dep'] in deps:
            deps.remove(edge['dep'])
    return deps


def publish_question(outbox,block,key,wake,marker=None,state=None):
    """Persist intent before any external effect; caller holds merge transaction."""
    if state is None:
        # Compatibility for isolated callers without a reservation.
        with Path(outbox).open('a') as f:
            f.write(block+'\n');f.flush();os.fsync(f.fileno())
        if marker is not None:Path(marker).touch()
        subprocess.run([*wake,key,block],check=True,capture_output=True,timeout=30)
        return
    q=Requests(state,time.time())
    with q.transaction():
        data=q.load()
        if not data['active']:raise ValueError('delivery needs active reservation')
        key=key+'-attempt-'+str(data['active'].get('attempt',1))
        data['active']['delivery']=dict(outbox=str(outbox),block=block,key=key,wake=list(wake),
            marker=str(marker) if marker is not None else None,attempts=0,next_retry=0,woken=False)
        q.save(data)
    _deliver(q,revalidate=False)


def _deliver(q,revalidate=True,repo='/home/khalid/work/baloot-platform'):
    # Caller holds merge lock; request transaction makes the retry receipt atomic.
    with q.transaction():
        alert=q.root/'enforcement-question-alert.json'
        try:data=q.load()
        except MalformedDelivery:
            # Even woken=False may follow an outbox append or a successful wake
            # before its acknowledgement was saved. Keep the authority pause;
            # only positive publication proof can support automatic recovery.
            raw=q.path.read_bytes()
            backup=q.root/('owner-request.invalid-'+hashlib.sha256(raw).hexdigest())
            fd,tmp=tempfile.mkstemp(prefix='.invalid-request-',dir=q.root)
            try:
                with os.fdopen(fd,'wb') as f:
                    f.write(raw);f.flush();os.fsync(f.fileno())
                try:os.link(tmp,backup)
                except FileExistsError:pass  # one immutable backup per invalid revision
            finally:os.unlink(tmp)
            return 1
        except (OSError,ValueError,KeyError,TypeError):return 1
        active=data['active']
        if q.expire(data):
            q.save(data);alert.unlink(missing_ok=True);return 0
        delivery=active.get('delivery') if active else None
        if active and not delivery:
            # Recovery for a killed publisher between reservation and intent.
            # Release without retiring: the same exact head can be requested again.
            alert.write_text(json.dumps(dict(severity='CRIT',reason=
                f"owner reservation without delivery intent released for retry: {active['kind']} #{active['pr']} {active['head']}"))+'\n')
            data['active']=None;q.save(data);return 1
        if not delivery or (delivery['woken'] and active['kind']!='GITHUB-APPROVAL'):
            alert.unlink(missing_ok=True);return 0
        if not delivery['woken'] and delivery['next_retry']>q.now:return 0
        if revalidate:
            try:
                from merge_slot import collect, ruleset_execution
                rows=collect(repo,q.root,active['pr'])
                if any(r.get('collection_error') for r in rows):raise ValueError('readiness evidence unavailable')
                execution=ruleset_execution(q.root,repo) if (active['kind']=='OWN-RULESET-PRE' or
                    any(r.get('task_code')=='CI-READY-2-P1B3B' for r in rows)) else None
                target=next((r for r in rows if r['number']==active['pr']),None)
                if target and active['kind']=='GITHUB-APPROVAL' and target['head']==active['head']:
                    if not active.get('diff') or target.get('diff')!=active['diff']:
                        q.retire(data,active,'exact .github diff changed')
                        q.save(data);alert.unlink(missing_ok=True);return 0
                    if target.get('task_code')=='CI-READY-2-P1B3B' and not q.current_execution(rows,execution,data):
                        raise ValueError('ruleset successor proof unavailable')
                q.refresh(data,rows,execution);q.save(data)
                if data['active'] is None:
                    alert.unlink(missing_ok=True);return 0
            except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
                alert.write_text(json.dumps(dict(severity='WARN',reason=f'owner question readiness unavailable: {exc}'))+'\n')
                return 1
        if delivery['woken']:
            alert.unlink(missing_ok=True);return 0
        try:
            token='<!-- OWNER-REQUEST:'+delivery['key']+' -->'
            outbox=Path(delivery['outbox'])
            text=outbox.read_text() if outbox.exists() else ''
            if token not in text:
                with outbox.open('a') as f:
                    f.write(delivery['block']+'\n'+token+'\n');f.flush();os.fsync(f.fileno())
            if delivery['marker'] is not None:Path(delivery['marker']).touch()
            subprocess.run([*delivery['wake'],delivery['key'],delivery['block']],
                           check=True,capture_output=True,timeout=30)
            delivery['woken']=True;alert.unlink(missing_ok=True)
        except (OSError,subprocess.SubprocessError) as error:
            delivery['attempts']+=1
            delivery['next_retry']=q.now+min(3600,60*2**min(delivery['attempts']-1,6))
            message=f"owner question delivery pending ({delivery['key']}), attempt {delivery['attempts']}: {error}"
            alert.write_text(json.dumps(dict(severity='CRIT' if delivery['attempts']>=3 else 'WARN',reason=message))+'\n')
            import sys
            print('WARN '+message,file=sys.stderr)
            q.save(data);return 1
        q.save(data);return 0


def deliver_questions(state,now=None):
    q=Requests(state,time.time() if now is None else now);q.root.mkdir(parents=True,exist_ok=True)
    with (q.root.parent/'.baloot.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return 0  # watchdog retries; never block the tick
        return _deliver(q)
