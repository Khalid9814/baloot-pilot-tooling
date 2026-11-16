"""Bounded worker -> central projection transport, after actual Task GO.

Locators name code-owned GO/run receipts; no JSON host or admitted flag grants
permission. Restart settlement replays only immutable original local results.
"""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import selectors
import shlex
import signal
import stat
import subprocess
import sys
import time
if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    if any(p.name == 'generations' for p in Path(__file__).resolve().parents):
        from landed_entry import fence
        fence(__file__)
from task_close import accounting as a,worker_projections as worker,run_custody as runs,source_profile
from task_close import worker_transport_recovery as recovery

LIMIT=1024*1024


class Held(ValueError):
    pass


class RPC:
    def __init__(self,central_state,ssh,timeout=20):
        self.state=Path(central_state)
        if not self.state.is_absolute() or '..' in self.state.parts:raise Held('invalid central state route')
        self.ssh=shlex.split(ssh) if isinstance(ssh,str) else list(ssh)
        if not self.ssh or any(not isinstance(v,str) or not v or '\0' in v for v in self.ssh):raise Held('invalid trusted SSH configuration')
        self.timeout=max(.1,min(20,float(timeout)));self.deadline=None

    def call(self,operation,args,*,holder=None,payload=None,timeout=None):
        if self.deadline is not None and self.deadline<=time.monotonic():raise Held('worker flush budget reached')
        raw=b'' if payload is None else json.dumps(payload,sort_keys=True,separators=(',',':')).encode()
        if len(raw)>LIMIT:raise Held('projection request exceeds byte bound')
        command=['env','TASK_CUSTODY_CONTEXT='+('' if holder is None else json.dumps(holder,separators=(',',':'))),
                 'python3',str(self.state.parent/'sup/task_custody.py'),operation,str(self.state),*map(str,args)]
        process=subprocess.Popen([*self.ssh,shlex.join(command)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE,start_new_session=True)
        result={};sent=0;complete=False;end=time.monotonic()+min(self.timeout,timeout if timeout is not None else self.timeout)
        if self.deadline is not None:end=min(end,self.deadline)
        try:
            with selectors.DefaultSelector() as poll:
                for stream,name in ((process.stdout,'stdout'),(process.stderr,'stderr')):
                    os.set_blocking(stream.fileno(),False);poll.register(stream,selectors.EVENT_READ,name);result[name]=bytearray()
                if raw:
                    os.set_blocking(process.stdin.fileno(),False);poll.register(process.stdin,selectors.EVENT_WRITE,'stdin')
                else:process.stdin.close()
                while poll.get_map():
                    left=end-time.monotonic()
                    if left<=0:raise Held('projection transport deadline; outcome unknown')
                    for key,_ in poll.select(min(.1,left)):
                        if key.data=='stdin':
                            try:sent+=os.write(key.fd,raw[sent:sent+65536])
                            except BrokenPipeError:sent=len(raw)
                            if sent==len(raw):poll.unregister(key.fileobj);key.fileobj.close()
                        else:
                            chunk=os.read(key.fd,65536)
                            if not chunk:poll.unregister(key.fileobj);key.fileobj.close();continue
                            result[key.data].extend(chunk)
                            if len(result[key.data])>(LIMIT if key.data=='stdout' else 65536):
                                raise Held('projection transport output exceeds bound; outcome unknown')
            process.wait(timeout=max(.01,end-time.monotonic()))
            if process.returncode:raise Held('central projection request refused or unconfirmed rc='+str(process.returncode))
            try:value=json.loads(result['stdout'])
            except (ValueError,UnicodeError):raise Held('central projection response unreadable; outcome unknown') from None
            complete=True;return value
        except subprocess.TimeoutExpired:raise Held('projection transport deadline; outcome unknown') from None
        finally:
            if not complete:
                try:os.killpg(process.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            if process.poll() is None:process.wait(timeout=2)
            for stream in (process.stdin,process.stdout,process.stderr):
                if stream and not stream.closed:stream.close()


@contextmanager
def generation_lock(state,generation):
    path=a.member(state,'.task-close/worker-transport-'+generation+'.mutex')
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'w') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):raise Held('regular worker transport mutex required')
        fcntl.flock(stream,fcntl.LOCK_EX);yield


def journal_path(publication):
    if not re.fullmatch('[0-9a-f]{32}',publication):raise Held('invalid actual publication locator')
    return '.task-close/worker-transport/'+publication+'.json'


def same_holder(go_holder,requested_holder):
    """Compare stable holder fields while preserving explicit handoff identity."""
    try:
        return (worker.holder_context(go_holder)==worker.holder_context(requested_holder) and
                go_holder.get('handoff')==requested_holder.get('handoff'))
    except (KeyError,TypeError,ValueError):
        return False


class Bridge:
    def __init__(self,state,central_state,ssh,*,timeout=20):
        self.state=worker.worker(state)
        self.rpc=RPC(central_state,ssh,timeout)

    def context(self,pr,pid,claim_generation,slot):
        publication=os.environ.get('TASK_EFFECT_PUBLICATION_ID','')
        value=self.rpc.call('projection-context',[pr,'sknana',pid,claim_generation,slot,publication])
        if not isinstance(value,dict):raise Held('no exact current Task/claim context')
        holder=worker.holder_context(value)
        if holder['claim'] is None or holder['claim']['pid']!=pid or holder['claim']['generation']!=claim_generation or holder['slot']!=slot:
            raise Held('central context differs from actual requested claim')
        return value

    def admitted(self,holder,mode,paths):
        publication=os.environ.get('TASK_EFFECT_PUBLICATION_ID','');path=journal_path(publication)
        go=a.load(self.state,'.task-close/task-effect-go/'+publication+'.json')
        if not isinstance(go,dict) or go.get('schema')!='task-effect-go/v1':raise Held('actual code-owned Task GO receipt required')
        custody=os.environ.get('TASK_EFFECT_CUSTODY_ID','')
        if not re.fullmatch('[0-9a-f]{64}',custody):raise Held('actual run custody locator required')
        value=a.load(self.state,'.task-close/run-custody/'+custody+'.json')
        if value is None:raise Held('actual local run custody missing')
        value=runs.registered(self.state,value);normalized=worker.holder_context(holder)
        if (go.get('publication_id')!=publication or go.get('run_custody_id')!=custody or go.get('kind')!='projection' or
                go.get('scope')!='authenticated-worker-session/v1' or
                go.get('mode')!=mode or go.get('paths')!=paths or
                not same_holder(go.get('holder'),holder) or
                any(go.get(k)!=normalized[k] or value.get(k)!=normalized[k] for k in ('task_code','generation','packet_sha256')) or
                go.get('publisheridentity')!=value['publisheridentity'] or value['publisheridentity']['pid']!=os.getpid() or
                value['pr']!=normalized['pr'] or os.getpgrp()!=value['group'] or os.getsid(0)!=value['group'] or
                not re.fullmatch('[0-9a-f]{64}',go.get('source_profile_sha256',''))):
            raise Held('Task GO receipt does not bind this actual projection publisher')
        actor=normalized['claim']['identity'] if normalized['claim'] else normalized['identity']
        if actor!=value['actoridentity']:raise Held('Task GO actor context changed')
        if source_profile.capture()['digest']!=go['source_profile_sha256']:raise Held('actual source profile differs from admitted source')
        runs.process(value['publisheridentity']);runs.shared_descriptor(os.getpid(),Path(value['resource']))
        return go,path

    def save(self,path,row):
        if len(json.dumps(row).encode())>LIMIT:raise Held('worker transport retention bound reached')
        a.store(self.state,path,row)

    def recover(self,row):
        result=recovery.recover(self.state,row);go=row['go'];holder=worker.holder_context(go['holder'])
        if result['holder']!=holder or [v['path'] for v in result['projections']]!=go['paths'] or result['handoff']!=go['holder'].get('handoff'):
            raise Held('original projection result identity differs')
        row['result']=result;row['result_sha256']=a.digest(result)
        self.save(journal_path(go['publication_id']),row);return result

    def settle(self,row):
        result=self.recover(row);go=row['go']
        payload={k:go[k] for k in ('publication_id','run_custody_id','task_code','generation','packet_sha256','mode','holder','source_profile_sha256')}
        payload.update(schema='worker-projection-publication/v1',settlement_token=go['settlement_token'],
                       result=result,result_sha256=a.digest(result))
        receipt=self.rpc.call('projection-settle',[go['task_code'],go['generation']],holder=go['holder'],payload=payload)
        expected={k:payload[k] for k in ('publication_id','run_custody_id','task_code','generation','packet_sha256','result_sha256')}
        if (not isinstance(receipt,dict) or receipt.get('schema')!='worker-projection-settlement/v1' or
                receipt.get('status')!='settled' or any(receipt.get(k)!=v for k,v in expected.items())):
            raise Held('exact original projection settlement receipt unconfirmed')
        row.update(phase='settled',receipt=receipt);self.save(journal_path(go['publication_id']),row)
        return receipt

    def publish(self,holder,mode,paths):
        if mode not in ('capture','working') or not paths or len(paths)>64 or len(set(paths))!=len(paths):
            raise Held('fixed bounded unique projection operation required')
        normalized=worker.holder_context(holder)
        for name in paths:worker.allowed(name,normalized)
        if mode=='working' and paths!=['working-'+str(normalized['pr'])]:raise Held('working operation path differs')
        if mode=='capture' and holder.get('handoff') is not None:raise Held('handoff requires actual working publication')
        go,path=self.admitted(holder,mode,paths)
        with generation_lock(self.state,normalized['generation']):
            row=a.load(self.state,path)
            if row is not None:
                if row['go']!=go:raise Held('immutable original GO identity changed')
                if row.get('phase')=='settled':return row['receipt']
                return self.settle(row)
            for pending in a.member(self.state,'.task-close/worker-transport').glob('*.json'):
                previous=a.load(self.state,'.task-close/worker-transport/'+pending.name)
                if previous['go']['generation']==normalized['generation'] and previous.get('phase')!='settled':
                    raise Held('earlier original projection receipt unresolved')
            previous=a.load(self.state,worker.row_path(normalized))
            before=None if previous is None else worker.load_capture(self.state,worker.holder_context(previous['holder']))
            row=dict(schema='worker-projection-transport/v1',go=go,phase='pending',result=None,
                before={} if before is None else recovery.fingerprints(before))
            self.save(path,row)
            if mode=='working':result=worker.working(self.state,holder)
            else:
                values={v['path']:v for v in worker.capture(self.state,holder,paths)}
                if any(n not in values for n in paths):raise Held('declared projection was not captured')
                result=dict(holder=normalized,projections=[values[n] for n in paths],handoff=None)
            row.update(result=result,result_sha256=a.digest(result));self.save(path,row)
            return self.settle(row)

    def working(self,pr,pid,claim_generation,slot):
        return self.publish(self.context(pr,pid,claim_generation,slot),'working',['working-'+str(pr)])

    def ack(self,holder,receipt):
        value=self.rpc.call('projection-ack',[holder['task_code'],holder['generation']],holder=holder,payload=receipt)
        if value!=receipt:raise Held('exact terminal worker ACK unconfirmed')
        self.save('.task-close/worker-transport-terminal/'+holder['generation']+'.json',value)
        return dict(status='acked',event_id=receipt['event_id'],receipt=value)

    def flush(self):
        end=time.monotonic()+20;results=[];self.rpc.deadline=end
        queue=a.load(self.state,'.task-close/worker-transport-queue.json') or dict(items=[],last=None)
        if (not isinstance(queue,dict) or not isinstance(queue.get('items'),list) or
                any(not isinstance(v,str) for v in queue['items'])):raise Held('invalid retained worker transport queue')
        items=list(dict.fromkeys(queue['items']));paths=sorted(a.member(self.state,'.task-close/worker-transport').glob('*.json'))
        start=next((i+1 for i,p in enumerate(paths) if p.name==queue.get('last')),0)
        for path in (paths[start:]+paths[:start])[:64]:
            try:
                row=a.load(self.state,'.task-close/worker-transport/'+path.name)
                key='publication:'+path.stem
                if row.get('phase')!='settled' and key not in items:items.append(key)
            except (OSError,ValueError,KeyError,TypeError,AttributeError) as error:
                results.append(dict(status='held',publication_id=path.stem,reason=str(error)))
            queue['last']=path.name
        for item in worker.pending(self.state):
            if item.get('status')=='held':results.append(item);continue
            generation=item['holder']['generation'];key='task:'+generation
            if a.load(self.state,'.task-close/worker-transport-terminal/'+generation+'.json') is None and key not in items:items.append(key)
        if len(items)>4096:raise Held('worker transport queue requires reconciliation')
        queue['items']=items;self.save('.task-close/worker-transport-queue.json',queue)
        count=len(items)
        try:
            for _ in range(count):
                if not items or time.monotonic()>=end:break
                key=items.pop(0);kind,identifier=key.split(':',1);done=False
                try:
                    if kind=='publication':
                        path=journal_path(identifier);row=a.load(self.state,path)
                        with generation_lock(self.state,row['go']['generation']):
                            receipt=row.get('receipt') if row.get('phase')=='settled' else self.settle(row)
                        results.append(dict(status='settled',publication_id=identifier,receipt=receipt));done=True
                    elif kind=='task':
                        if not re.fullmatch('[0-9a-f]{32}',identifier):raise Held('invalid frozen worker Task locator')
                        row=a.load(self.state,'.task-close/worker-projections/'+identifier+'.json')
                        holder=worker.holder_context(row['holder']);row=worker.load_capture(self.state,holder)
                        complete=[v['complete'] for v in row['plans'].values() if v.get('complete') is not None]
                        if len(complete)>1:raise Held('ambiguous retained worker terminal receipt')
                        if complete:
                            results.append(self.ack(holder,complete[0]));done=True
                        else:
                            plan=self.rpc.call('projection-plan',[holder['task_code'],holder['generation']],holder=holder)
                            if plan is None:results.append(dict(status='awaiting-terminal',generation=identifier))
                            else:
                                receipt=worker.apply(self.state,holder,plan)
                                if receipt['status']!='retired':results.append(receipt)
                                else:results.append(self.ack(holder,receipt));done=True
                    else:raise Held('invalid worker transport queue item')
                except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError) as error:
                    results.append(dict(status='held',item=key,reason=str(error)))
                if not done:items.append(key)
                queue['items']=items;self.save('.task-close/worker-transport-queue.json',queue)
        finally:self.rpc.deadline=None
        return results


def main(args):
    command,state,central,ssh,*values=args;bridge=Bridge(state,central,ssh)
    if command=='working' and len(values)==4:return bridge.working(int(values[0]),int(values[1]),values[2],int(values[3]))
    if command=='capture' and len(values)>=2:
        holder=json.loads(values[0]);return bridge.publish(holder,'capture',sorted(values[1:]))
    if command=='flush' and not values:return bridge.flush()
    raise Held('invalid worker transport command')


if __name__=='__main__':
    try:print(json.dumps(main(sys.argv[1:]),sort_keys=True))
    except (OSError,ValueError,KeyError,TypeError,AttributeError,subprocess.SubprocessError) as error:
        print(json.dumps(dict(status='held',reason=type(error).__name__+': '+str(error))));sys.exit(75)
