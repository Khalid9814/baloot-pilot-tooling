"""Durable owner-request lifecycle. Pure clock/readiness decisions, kernel flock.

No approval is created here and no owner answer is written. `reserve` is called
only after readiness was established, immediately before publishing the question.
The same reservation file governs github, owner-merge and ruleset requests.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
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
import uuid
from merge_slot import askable, ready, ordered

TTL=12*3600
KINDS={'GITHUB-APPROVAL','MERGE-APPROVAL','OWN-RULESET-PRE'}
RETRYABLE={'12h expired','head behind main, red or review no longer PASS','exact .github diff changed'}


class MalformedDelivery(ValueError):
    def __init__(self,message,data):
        super().__init__(message);self.data=data


def completion_valid(delivery,receipt):
    return (isinstance(receipt,dict) and
        isinstance(receipt.get('attempt'),str) and bool(re.fullmatch('[0-9a-f]{32}',receipt['attempt'])) and
        receipt.get('key')==delivery['key'] and
        receipt.get('message_sha256')==hashlib.sha256(delivery['block'].encode()).hexdigest() and
        receipt.get('status') in ('success','failure','uncertain') and
        type(receipt.get('completed_at')) in (int,float) and math.isfinite(receipt['completed_at']))


def _pending(q,data,delivery,error):
    delivery['attempts']+=1
    delivery['next_retry']=q.now+min(3600,60*2**min(delivery['attempts']-1,6))
    message=f"owner question delivery pending ({delivery['key']}), attempt {delivery['attempts']}: {error}"
    (q.root/'enforcement-question-alert.json').write_text(json.dumps(dict(
        severity='CRIT' if delivery['attempts']>=3 else 'WARN',reason=message))+'\n')
    import sys
    print('WARN '+message,file=sys.stderr)
    q.save(data);return 1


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
            if 'inflight' in d:
                flight=d['inflight']
                if (not isinstance(flight,dict) or set(flight)!={'attempt','receipt','deadline'} or
                    not isinstance(flight.get('attempt'),str) or not re.fullmatch('[0-9a-f]{32}',flight['attempt']) or
                    not isinstance(flight.get('receipt'),str) or
                    Path(flight['receipt']).absolute()!= (self.root/'owner-delivery-receipts'/(flight['attempt']+'.json')).absolute() or
                    type(flight.get('deadline')) not in (int,float) or not math.isfinite(flight['deadline'])):
                    invalid('invalid in-flight notification receipt',r if request is r['active'] else None)
            if 'completion' in d and (not completion_valid(d,d['completion']) or d['completion']['status']!='success'):
                invalid('invalid completed notification receipt',r if request is r['active'] else None)
            if 'ask' in d:
                from owner_delivery.ask import validate as validate_ask
                validate_ask(d, lambda message: invalid(message, r if request is r['active'] else None))
            if 'last_attempt' in d and (not isinstance(d['last_attempt'],str) or not re.fullmatch('[0-9a-f]{32}',d['last_attempt'])):
                invalid('invalid terminal notification attempt',r if request is r['active'] else None)
        return r

    def save(self,data):
        fd,tmp=tempfile.mkstemp(prefix='.request-',dir=self.root)
        try:
            with os.fdopen(fd,'w') as f:
                json.dump(data,f);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            directory=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(directory)
            finally:os.close(directory)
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
            elif not (askable(row,current['kind']) if current['kind']=='GITHUB-APPROVAL' else ready(row)):
                reason='head behind main, red or review no longer PASS'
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
        result=None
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
            durable=False
            # Reservation, durable outbox publication and wake scheduling precede
            # any competing guard/PUT. A durable delivery retries independently.
            if publish is not None:
                from owner_delivery.defer import defer_delivery
                try:
                    with defer_delivery():publish(result)
                except (OSError,ValueError,subprocess.SubprocessError):
                    with self.transaction():
                        data=self.load()
                        if data['active']==result:
                            data['active']=None;self.save(data)
                    raise
            if publish is not None:
                with self.transaction():
                    data=self.load();active=data['active']
                    durable=(active is not None and
                        all(active.get(k)==result.get(k) for k in ('kind','pr','head','requested','attempt')) and
                        isinstance(active.get('delivery'),dict))
        if publish is not None and durable:
            _deliver(self, revalidate=False)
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
    from owner_delivery.defer import delivery_deferred
    if not delivery_deferred():_deliver(q,revalidate=False)


@contextmanager
def _delivery_merge_lock(q,lock=None):
    owned=lock is None
    if owned:
        lock=(q.root.parent/'.baloot.lock').open('a')
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close();yield None;return
    released=False
    def release():
        nonlocal released
        # Borrowed descriptors belong to the caller's merge transaction.
        if owned and not released:
            fcntl.flock(lock,fcntl.LOCK_UN);released=True
    try:yield release
    finally:
        release()
        if owned:lock.close()


def _deliver(q,revalidate=True,repo='/home/khalid/work/baloot-platform'):
    """Persist a delivery attempt, run its notifier unlocked, then record it."""
    from owner_delivery.ask import deliver_if_ask

    ask_result = deliver_if_ask(q, revalidate, repo)
    if ask_result is not None:
        return ask_result
    with _delivery_merge_lock(q) as release_merge:
        if release_merge is None:return 0
        command=None; identity=None; delivery_key=None; attempt=None; receipt=None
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
            if (
                delivery
                and delivery['woken']
                and 'completion' not in delivery
                and delivery.get('ask', {}).get('status') != 'sent'
            ):
                # Pre-receipt versions acknowledged scheduler success. That bit has
                # no delivery authority; migrate to a bounded real notification.
                delivery['woken']=False;q.save(data)
            if active and not delivery:
                # Recovery for a killed publisher between reservation and intent.
                # Release without retiring: the same exact head can be requested again.
                alert.write_text(json.dumps(dict(severity='CRIT',reason=
                    f"owner reservation without delivery intent released for retry: {active['kind']} #{active['pr']} {active['head']}"))+'\n')
                data['active']=None;q.save(data);return 1
            if not delivery or (delivery['woken'] and active['kind']!='GITHUB-APPROVAL'):
                alert.unlink(missing_ok=True);return 0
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
                    q.refresh(data,rows,execution);q.save(data)
                    if data['active'] is None:
                        alert.unlink(missing_ok=True);return 0
                except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
                    alert.write_text(json.dumps(dict(severity='WARN',reason=f'owner question readiness unavailable: {exc}'))+'\n')
                    return 1
            if delivery['woken']:
                alert.unlink(missing_ok=True);return 0
            # A transient scheduler's exit 0 proves only enqueueing. Only the
            # attempt-bound terminal receipt written by the notifier proves delivery.
            inflight=delivery.get('inflight')
            if inflight:
                try:
                    from repair_lifecycle.records import read
                    from decision_inventory import _unique_json_object
                    raw=read(Path(inflight['receipt']),65536,missing=None)
                    if raw is not None:
                        parsed=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique_json_object)
                        if (not completion_valid(delivery,parsed) or
                            parsed['attempt']!=inflight['attempt']):
                            raise ValueError('invalid or mismatched terminal wake receipt')
                        delivery['last_attempt']=inflight['attempt'];delivery.pop('inflight')
                        if parsed['status']=='success':
                            delivery['woken']=True
                            delivery['completion']={key:parsed[key] for key in (
                                'attempt','key','message_sha256','status','completed_at')}
                            alert.unlink(missing_ok=True);q.save(data);return 0
                        return _pending(q,data,delivery,'terminal notification '+parsed['status'])
                    if q.now<inflight['deadline']:
                        # Keep an observable pending alert, without dispatching again.
                        alert.write_text(json.dumps(dict(severity='WARN',reason='owner question scheduled; actual notification pending'))+'\n')
                        return 0
                    if delivery['next_retry']>q.now:return 0
                    delivery['last_attempt']=inflight['attempt'];delivery.pop('inflight')
                    return _pending(q,data,delivery,'notification completion unknown after deadline')
                except (OSError,ValueError,KeyError,TypeError) as error:
                    # A malformed receipt is not delivery proof. Retain the attempt
                    # until its bounded deadline, then retry using a fresh identity.
                    if q.now>=inflight.get('deadline',q.now):
                        delivery['last_attempt']=inflight.get('attempt');delivery.pop('inflight',None)
                    return _pending(q,data,delivery,error)
            if delivery['next_retry']>q.now:return 0
            try:
                token='<!-- OWNER-REQUEST:'+delivery['key']+' -->'
                outbox=Path(delivery['outbox'])
                text=outbox.read_text() if outbox.exists() else ''
                if token not in text:
                    with outbox.open('a') as f:
                        f.write(delivery['block']+'\n'+token+'\n');f.flush();os.fsync(f.fileno())
                if delivery['marker'] is not None:Path(delivery['marker']).touch()
                attempt=uuid.uuid4().hex
                receipt_root=q.root/'owner-delivery-receipts';receipt_root.mkdir(exist_ok=True)
                receipt=receipt_root/(attempt+'.json')
                delivery['inflight']=dict(attempt=attempt,receipt=str(receipt),deadline=q.now+30)
                delivery.setdefault('channel','wake')
                # Save the receipt identity BEFORE scheduling. A crash after enqueue
                # reconciles the same attempt instead of publishing another message.
                q.save(data)
                wake=list(delivery['wake'])
                if Path(wake[0]).name=='systemd-run':
                    # Retained outbox records may predate launcher fencing. Upgrade
                    # the exact legacy notifier suffix before giving it to the
                    # user manager, which cannot inherit our runtime namespace.
                    if (len(wake)>=2 and wake[-2]=='bash' and
                        wake[-1].endswith('/baloot-autopilot3/sup/wake-supervisor.sh')):
                        wake[-2:]=['/usr/bin/python3','-B',
                                  '/home/khalid/work/baloot-autopilot3/sup/run-landed.py',
                                  'sup/wake-supervisor.sh']
                    wake[1:1]=['--unit=owner-question-'+attempt,'--property=RuntimeMaxSec=25']
                command=[*wake,delivery['key'],delivery['block'],'--receipt',str(receipt),'--attempt',attempt]
                identity=(active['kind'],active['pr'],active['head'],active['requested'],active.get('attempt',1))
                delivery_key=delivery['key']
            except (OSError,ValueError,subprocess.SubprocessError) as error:
                return _pending(q,data,delivery,error)
            q.save(data)
        # The notifier can take 30 seconds and must never own either state lock.
        release_merge()
        error=None;result=None
        try:
            subprocess.run(command,check=True,capture_output=True,timeout=30)
            if Path(receipt).exists():
                parsed=json.loads(Path(receipt).read_text())
                if (Path(receipt).is_symlink() or not completion_valid({'key':delivery_key,'block':data['active']['delivery']['block']},parsed)
                        or parsed['attempt']!=attempt):
                    raise ValueError('invalid or mismatched terminal wake receipt')
                result=parsed
        except (OSError,ValueError,subprocess.SubprocessError) as exc:error=exc
        with q.transaction():
            q.now=time.time()
            try:latest=q.load()
            except (OSError,ValueError,KeyError,TypeError):return 1
            current=latest['active']
            current_id=((current or {}).get('kind'),(current or {}).get('pr'),(current or {}).get('head'),
                        (current or {}).get('requested'),(current or {}).get('attempt',1))
            d=(current or {}).get('delivery')
            if current_id!=identity or not d or d.get('key')!=delivery_key or d.get('inflight',{}).get('attempt')!=attempt:
                return 1
            alert=q.root/'enforcement-question-alert.json'
            if result and result.get('status')=='success':
                d['last_attempt']=attempt;d.pop('inflight');d['woken']=True;d['completion']=result
                alert.unlink(missing_ok=True);q.save(latest);return 0
            if result is None and error is None:
                alert.write_text(json.dumps(dict(severity='WARN',reason='owner question scheduled; actual notification pending'))+'\n')
                q.save(latest);return 0
            if result:
                d['last_attempt']=attempt;d.pop('inflight')
            elif isinstance(error,subprocess.CalledProcessError) and not Path(receipt).exists():
                d.pop('inflight',None)
            reason=error or ('terminal notification '+result['status'] if result else 'notification pending')
            return _pending(q,latest,d,reason)


def deliver_questions(state,now=None):
    q=Requests(state,time.time() if now is None else now);q.root.mkdir(parents=True,exist_ok=True)
    with (q.root.parent/'.baloot.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return 0
        fcntl.flock(lock,fcntl.LOCK_UN)
    return _deliver(q)
