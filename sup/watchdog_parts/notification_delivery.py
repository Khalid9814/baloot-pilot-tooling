"""Durable per-occurrence/channel alert delivery; unknown effects never resend."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
import time
import uuid

HEADER='# notification-delivery projection v1\n'
TERMINAL={'confirmed','disabled'}
MAX_BYTES=512*1024


def sha(raw):return hashlib.sha256(raw).hexdigest()


def read(path):
    for parent in Path(path).parents:
        if parent.is_symlink():raise ValueError('symlink notification ancestor')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,'rb') as stream:
        before=os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size>MAX_BYTES:raise ValueError('nonregular/oversized notification input')
        raw=stream.read(MAX_BYTES+1);after=os.fstat(stream.fileno())
    fields=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
    if len(raw)>MAX_BYTES or len(raw)!=before.st_size or fields(before)!=fields(after):raise ValueError('notification input changed')
    return raw


def save(path,value,*,text=False):
    from pr_lifecycle import save as atomic
    if any(part.is_symlink() for part in (path,*path.parents)):raise ValueError('symlink notification journal')
    atomic(path,value,text=text,durable=True)


@contextmanager
def locked(path):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    with os.fdopen(fd,'w') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):raise ValueError('nonregular notification lock')
        fcntl.flock(stream,fcntl.LOCK_EX)
        yield


def append_outbox(directory,lines):
    from watchdog_parts.notification_paths import watchdog_directory
    directory=watchdog_directory(directory)
    with locked(directory/'.notification-source.lock'):
        from watchdog_parts.notification_publication import recover_locked
        recover_locked(directory)
        path=directory/'outbox.txt'
        if path.exists() and (raw:=read(path)) and not raw.endswith(b'\n'):
            raise ValueError('partial notification outbox retained; no concatenating append')
        fd=os.open(directory/'outbox.txt',os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        from watchdog_parts.notification_source import encode_source
        with os.fdopen(fd,'wb') as out:
            if not stat.S_ISREG(os.fstat(out.fileno()).st_mode):raise ValueError('nonregular notification outbox')
            out.write(encode_source(lines));out.flush();os.fsync(out.fileno())
        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)


class Delivery:
    def __init__(self,pilot):
        from watchdog_parts.notification_paths import absolute,pilot_root,state_root
        self.alias=absolute(pilot);self.pilot=pilot_root(pilot)
        self.w=state_root(self.pilot)/'watchdog';self.root=self.w/'delivery'
        for path in (self.root/'events',self.root/'history',self.root/'queue',self.root/'imports',self.root/'staging',self.root/'escalations'):
            for part in (path,*path.parents):
                if part.is_symlink():raise ValueError('symlink notification directory')
            path.mkdir(parents=True,exist_ok=True,mode=0o700)
            for directory in (path,self.root,self.w,self.w.parent,self.pilot):
                fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
                try:os.fsync(fd)
                finally:os.close(fd)

    def directory(self,eid):
        if not re.fullmatch('[0-9a-f]{64}',eid):raise ValueError('invalid notification ID')
        path=self.root/'events'/eid
        return path if path.exists() else self.root/'history'/eid

    def event(self,eid):
        value=json.loads(read(self.directory(eid)/'event.json'))
        if (not isinstance(value,dict) or value.get('id')!=eid or not isinstance(value.get('message'),str) or
                sha(value['message'].encode())!=value.get('message_sha256') or
                not isinstance(value.get('source'),str) or not re.fullmatch(r'(?:[0-9a-f]{32}|[0-9a-f]{64})',value['source']) or
                type(value.get('index')) is not int or not 0<=value['index']<256 or
                sha((value['source']+'\0'+str(value['index'])+'\0'+value['message']).encode())!=eid or
                type(value.get('created')) not in (int,float) or not math.isfinite(value['created']) or
                value.get('channels')!=(['telegram','wake'] if value['message'].startswith('CRITICAL') else ['telegram'])):
            raise ValueError('notification event identity differs')
        return value

    def channel(self,eid,name):
        path=self.directory(eid)/(name+'.json')
        value=json.loads(read(path)) if path.exists() or path.is_symlink() else None
        if value is not None and (not isinstance(value,dict) or value.get('event')!=eid or value.get('channel')!=name or
                value.get('message_sha256')!=self.event(eid)['message_sha256'] or value.get('status') not in {'reserved','rejected','confirmed','disabled'}):
            raise ValueError('notification channel identity differs')
        if value is not None and value['status']!='disabled' and (
                not isinstance(value.get('attempt'),str) or not re.fullmatch('[0-9a-f]{32}',value['attempt']) or
                type(value.get('attempts')) is not int or not 1<=value['attempts']<=3 or
                type(value.get('started')) not in (int,float) or not math.isfinite(value['started'])):
            raise ValueError('notification attempt identity differs')
        return value

    def complete(self,eid):
        return all((self.channel(eid,c) or {}).get('status') in TERMINAL for c in self.event(eid)['channels'])

    def ids(self):
        result=[]
        for path in sorted((self.root/'events').iterdir()):
            event=self.event(path.name);receipt=self.root/'imports'/(event['source']+'.done')
            if receipt.exists() and path.name in json.loads(read(receipt))['events']:result.append(path.name)
        return result

    def import_raw(self,source,raw):
        receipt=self.root/'imports'/(source+'.done')
        if receipt.exists():
            old=json.loads(read(receipt))
            if old['sha256']!=sha(raw):raise ValueError('notification import bytes changed')
            return old['events']
        from watchdog_parts.notification_source import decode_source
        lines=decode_source(raw)
        active={self.event(e)['message']:e for e in self.ids() if not self.complete(e)};ids=[]
        for index,line in enumerate(lines):
            eid=sha((source+'\0'+str(index)+'\0'+line).encode())
            if line in active:eid=active[line]
            else:
                directory=self.root/'events'/eid
                if not directory.exists():
                    stage=self.root/'staging'/eid;stage.mkdir(exist_ok=True,mode=0o700)
                    save(stage/'event.json',dict(id=eid,source=source,index=index,message=line,message_sha256=sha(line.encode()),
                        created=time.time(),channels=['telegram','wake'] if line.startswith('CRITICAL') else ['telegram']))
                    os.rename(stage,directory)
                    for parent in (directory.parent,stage.parent):
                        fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY)
                        try:os.fsync(fd)
                        finally:os.close(fd)
                if self.event(eid)['message']!=line:raise ValueError('notification import collision')
                active[line]=eid
            ids.append(eid)
        save(receipt,dict(source=source,sha256=sha(raw),events=ids))
        return ids

    def source_problem(self,path,error):
        ticket=self.root/'escalations'/('source-'+sha(os.fsencode(path))+'.json')
        if ticket.is_symlink():raise ValueError('symlink notification source diagnostic')
        if not ticket.exists():
            save(ticket,dict(source=str(path),status='retained-source-reconciliation-required',
                error=type(error).__name__,reason=str(error)[:200],first_observed=time.time()))

    def clear_source(self,path):
        (self.root/'escalations'/('source-'+sha(os.fsencode(path))+'.json')).unlink(missing_ok=True)

    def owned_source(self,value):
        from watchdog_parts.notification_paths import source_path
        path=source_path(value,self.alias,self.pilot)
        return path in (self.w/'pending.txt',self.w/'outbox.txt') or path.parent==self.w/'spool' and path.suffix=='.txt'

    def projection_extras(self,raw):
        from watchdog_parts.notification_source import decode_projection
        rows=decode_projection(raw[len(HEADER.encode()):]);anchored=any(r['events'] is not None for r in rows)
        known={self.event(e)['message'] for e in self.ids()};extra=[];receipts={}
        for row in rows:
            if row['events'] is not None:
                for eid in row['events']:
                    event=self.event(eid);source=event['source']
                    if source not in receipts:receipts[source]=json.loads(read(self.root/'imports'/(source+'.done')))
                    receipt=receipts[source]
                    if (event['message']!=row['message'] or not isinstance(receipt,dict) or
                            receipt.get('source')!=event['source'] or not isinstance(receipt.get('events'),list) or eid not in receipt['events']):
                        raise ValueError('notification view is not bound to an imported event')
                    if self.directory(eid).parent==self.root/'history' and not self.complete(eid):
                        raise ValueError('notification view references nonterminal history')
            elif row['message'] not in known:
                if not anchored:raise ValueError('unbound legacy projection retained for reconciliation')
                extra.append(row['message'])
        return extra

    def ingest(self,extra=None):
        from watchdog_parts.notification_paths import source_path
        from watchdog_parts.notification_source import encode_source
        if extra is not None:extra=source_path(extra,self.alias,self.pilot)
        errors=[]
        with locked(self.w/'.notification-source.lock'):
            from watchdog_parts.notification_publication import recover_locked
            recover_locked(self.w)
            spool=self.w/'spool';sources=[self.w/'pending.txt',self.w/'outbox.txt']
            if spool.is_symlink() or spool.exists() and not spool.is_dir():
                error=ValueError('unsafe notification spool inventory retained')
                self.source_problem(spool,error);errors.append(error)
            else:sources+=sorted(spool.glob('*.txt'))
            selected=None
            if extra and Path(extra) not in sources:
                raw=read(Path(extra));info=Path(extra).stat()
                identity=sha((str(Path(extra).absolute())+str((info.st_dev,info.st_ino,info.st_mtime_ns,info.st_ctime_ns))+sha(raw)).encode())
                selected=self.import_raw(identity,raw)
            for path in sources:
                if not path.exists() and not path.is_symlink():continue
                try:
                    raw=read(path)
                    if path==self.w/'pending.txt' and raw.startswith(HEADER.encode()):
                        if not raw.endswith(b'\n'):
                            self.source_problem(path,ValueError('incomplete notification append retained'));continue
                        extra_lines=self.projection_extras(raw)
                        if extra_lines:self.import_raw(sha(raw),encode_source(extra_lines))
                        self.clear_source(path);continue
                    if raw and not raw.endswith(b'\n'):
                        self.source_problem(path,ValueError('incomplete notification source retained'));continue
                    destination=self.root/'queue'/(uuid.uuid4().hex+'.txt')
                    os.rename(path,destination)
                    for directory in (destination.parent,path.parent):
                        fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
                        try:os.fsync(fd)
                        finally:os.close(fd)
                    self.clear_source(path)
                except (OSError,ValueError) as error:
                    self.source_problem(path,error);errors.append(error)
            for path in sorted((self.root/'queue').glob('*.txt')):
                try:
                    from watchdog_parts.notification_batches import import_owned
                    raw=read(path);import_owned(self,path.stem,raw)
                    if read(path)!=raw:raise ValueError('notification source changed after import; retained')
                    path.unlink();self.clear_source(path)
                    fd=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY)
                    try:os.fsync(fd)
                    finally:os.close(fd)
                except (OSError,ValueError) as error:
                    self.source_problem(path,error);errors.append(error)
            try:self._project()
            except (OSError,ValueError) as error:
                self.source_problem(self.w/'pending.txt',error);errors.append(error)
            if errors:raise errors[0]  # preserve original failure type; no skip
            return selected

    def project(self):
        with locked(self.w/'.notification-source.lock'):
            try:self._project()
            except (OSError,ValueError) as error:
                self.source_problem(self.w/'pending.txt',error);raise

    def _project(self):
        pending=self.w/'pending.txt';snapshot={}
        for eid in self.ids():
            if not self.complete(eid):snapshot.setdefault(self.event(eid)['message'],[]).append(eid)
        lines=sorted(snapshot)
        if pending.exists() or pending.is_symlink():
            raw=read(pending)
            if not raw.endswith(b'\n'):
                self.source_problem(pending,ValueError('incomplete notification append retained'));return
            if not raw.startswith(HEADER.encode()):raise ValueError('legacy notification input awaits import')
            if self.projection_extras(raw):raise ValueError('new notification append awaits import')
        if lines:
            from watchdog_parts.notification_source import encode_projection
            rows=[];projected=set();size=len(HEADER.encode())
            for line in lines:
                encoded=encode_projection(line,snapshot[line]);width=len(encoded)
                if len(rows)>=256 or size+width>MAX_BYTES:break
                rows.append(encoded);projected.add(line);size+=width
            if not rows:raise ValueError('notification projection cannot fit one whole event')
            save(pending,HEADER+b''.join(rows).decode(),text=True)
        else:
            projected=set()
            pending.unlink(missing_ok=True)
            fd=os.open(pending.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)
        self.clear_source(pending)
        # Archive only after the projection is durable; queued import receipts
        # still resolve the original terminal identity without scanning history.
        for eid in self.ids():
            if self.event(eid)['message'] not in projected and self.complete(eid):
                os.rename(self.root/'events'/eid,self.root/'history'/eid)
        for directory in (self.root/'history',self.root/'events'):
            fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
            try:os.fsync(fd)
            finally:os.close(fd)

    def escalate(self,eid,channel,record,reason):
        path=self.root/'escalations'/(eid+'-'+channel+'.json')
        if path.exists():return  # retain first observation, never renew its age
        save(path,dict(event=eid,channel=channel,message_sha256=self.event(eid)['message_sha256'],
            status='supervisor-reconciliation-required',reason=reason,attempt=record.get('attempt')))

    def clear(self,eid,channel):
        (self.root/'escalations'/(eid+'-'+channel+'.json')).unlink(missing_ok=True)

    def deliver(self,channel,adapter,selected=None):
        ok=True
        with locked(self.root/('.'+channel+'.lock')):
            for eid in self.ids() if selected is None else selected:
                event=self.event(eid)
                if channel not in event['channels']:continue
                path=self.directory(eid)/(channel+'.json');record=self.channel(eid,channel)
                if record and record['status'] in TERMINAL:self.clear(eid,channel);continue
                now=time.time()
                if record and record.get('attempt'):
                    result=adapter.reconcile(event,record,path.parent)
                    if result and result['status'] in ('confirmed','disabled'):
                        record.update(result);save(path,record);self.clear(eid,channel);continue
                    if result and result['status']=='rejected':record.update(result);save(path,record)
                    if record['status']!='rejected':
                        self.escalate(eid,channel,record,'outcome unknown; retained without resending');ok=False;continue
                    if record['attempts']>=3 or not record.get('retryable',False):
                        self.escalate(eid,channel,record,'verified refusal requires repair');ok=False;continue
                    if now<record['retry_at']:ok=False;continue
                prepared=adapter.prepare(event)
                if prepared['status']=='disabled':
                    save(path,dict(event=eid,channel=channel,message_sha256=event['message_sha256'],**prepared));self.clear(eid,channel);continue
                if prepared['status']!='ready':
                    if now-event['created']>=900:self.escalate(eid,channel,record or {},prepared['reason'])
                    ok=False;continue
                record=dict(event=eid,channel=channel,message_sha256=event['message_sha256'],status='reserved',
                    attempt=uuid.uuid4().hex,attempts=(record or {}).get('attempts',0)+1,started=now)
                save(path,record)
                adapter.send(event,record,path.parent)
                result=adapter.reconcile(event,record,path.parent)
                if result:record.update(result);save(path,record)
                if record['status'] not in TERMINAL:
                    self.escalate(eid,channel,record,'delivery unconfirmed; retained');ok=False
                else:self.clear(eid,channel)
        return ok


def main():
    p=argparse.ArgumentParser();p.add_argument('command',choices=['import','telegram','wake','project','frame']);p.add_argument('pilot');p.add_argument('source',nargs='?');args=p.parse_args()
    if Path(args.pilot).resolve()!=Path(__file__).resolve().parents[2]:raise ValueError('notification code root differs from qualified entry')
    if args.command=='frame':
        from watchdog_parts.notification_source import encode_source
        if args.source is None:raise ValueError('notification frame message required')
        sys.stdout.buffer.write(encode_source([args.source]));return 0
    delivery=Delivery(args.pilot)
    if args.command=='import':delivery.ingest(args.source);return 0
    if args.command=='project':delivery.project();return 0
    from watchdog_parts.notification_transport import Adapter
    selected=None;retained=False
    try:
        if args.source:selected=delivery.ingest(args.source)
    except (OSError,ValueError) as error:
        if not delivery.owned_source(args.source):raise
        retained=True;print('notification source retained: '+type(error).__name__,file=sys.stderr)
    delivered=delivery.deliver(args.command,Adapter(delivery.pilot,args.command),selected)
    return 0 if delivered and not retained else 1


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    from landed_entry import fence
    fence(__file__)
    try:raise SystemExit(main())
    except (OSError,ValueError,KeyError,TypeError) as error:
        print('notification delivery retained: '+type(error).__name__,file=sys.stderr);raise SystemExit(1)
