"""Explicit report submissions and exact read/ack receipts; never task completion."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import stat

NAME='submitted-reports.json'
MARKER='submitted-reports-initialized.json'
LIMIT=1024*1024
REGISTRY_LIMIT=4*LIMIT
HISTORY_LIMIT=4096
ACTIVE_BYTES=16*LIMIT
FIELDS={'id','task','path','generation','sha256','length','revision','read_token','acked'}


def encoded(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
def digest(raw):return hashlib.sha256(raw).hexdigest()


def decoded(raw):
    def unique(pairs):
        value={}
        for key,item in pairs:
            if key in value:raise ValueError('duplicate report registry field')
            value[key]=item
        return value
    return json.loads(raw,object_pairs_hook=unique)


def relative(value):
    if (not isinstance(value,str) or not value or len(value)>1024 or '\\' in value or
            any(ord(c)<32 for c in value) or PurePosixPath(value).is_absolute() or
            any(p in ('.','..','.git') for p in value.split('/')) or str(PurePosixPath(value))!=value):
        raise ValueError('report requires a canonical relative path inside tasks root')
    return value


@contextmanager
def directory(path,create=False):
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts:raise ValueError('report roots must be absolute and canonical')
    fd=os.open(path.anchor,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        for part in path.parts[1:]:
            if create:
                try:os.mkdir(part,0o700,dir_fd=fd)
                except FileExistsError:pass
                # Retry durability even for EEXIST: an earlier mkdir may have
                # succeeded before its parent fsync failed or was interrupted.
                os.fsync(fd)
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=child
        yield fd
    finally:os.close(fd)


def read_regular(root,path,limit):
    parts=relative(path).split('/')
    with directory(root) as top:
        fd=os.dup(top)
        try:
            for part in parts[:-1]:
                child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                os.close(fd);fd=child
            leaf=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
            with os.fdopen(leaf,'rb') as stream:
                before=os.fstat(stream.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_size>limit:raise ValueError('report input is nonregular or oversized')
                raw=stream.read(limit+1);after=os.fstat(stream.fileno())
                stamp=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                if len(raw)>limit or len(raw)!=before.st_size or stamp(before)!=stamp(after):raise ValueError('report input changed while reading')
                return raw
        finally:os.close(fd)


def latest(rows):return {(r['task'],r['path']):r for r in rows}


def identity(row):return {k:row[k] for k in ('task','path','generation','sha256','length','revision')}


def public(row):return {key:value for key,value in row.items() if key!='read_token'}


def registry(state,tasks):
    value=decoded(read_regular(state,NAME,REGISTRY_LIMIT))
    if (not isinstance(value,dict) or set(value)!={'version','tasks_root','reports'} or
            type(value['version']) is not int or value['version']!=1 or value['tasks_root']!=str(Path(tasks)) or
            not isinstance(value['reports'],list) or len(value['reports'])>HISTORY_LIMIT):raise ValueError('report registry schema/root differs')
    seen=set()
    for number,row in enumerate(value['reports'],1):
        if not isinstance(row,dict) or set(row)!=FIELDS:raise ValueError('report registry entry fields differ')
        relative(row['path'])
        if (not isinstance(row['task'],str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}',row['task']) or
                not isinstance(row['generation'],str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',row['generation']) or
                not isinstance(row['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',row['sha256']) or
                type(row['length']) is not int or not 0<=row['length']<=LIMIT or row['revision']!=number or
                type(row['revision']) is not int or type(row['acked']) is not bool or
                row['read_token'] is not None and not isinstance(row['read_token'],str)):
            raise ValueError('report registry entry malformed')
        if row['read_token'] is not None and not re.fullmatch('[0-9a-f]{64}',row['read_token']):raise ValueError('report read token malformed')
        if row['acked'] and row['read_token'] is None:raise ValueError('acknowledged report lacks read receipt')
        if row['id']!=digest(encoded(identity(row))) or row['id'] in seen:raise ValueError('report registry identity differs')
        seen.add(row['id'])
    if sum(r['length'] for r in latest(value['reports']).values())>ACTIVE_BYTES:raise ValueError('registered reports exceed observation byte budget')
    return value


def save(fd,value,name=NAME):
    raw=encoded(value)
    if len(raw)>REGISTRY_LIMIT:raise ValueError('report registry exceeds byte budget')
    temporary='.submitted-reports-'+secrets.token_hex(16)
    leaf=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    try:
        with os.fdopen(leaf,'wb') as stream:
            if stream.write(raw)!=len(raw):raise OSError('short report registry write')
            stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,name,src_dir_fd=fd,dst_dir_fd=fd);os.fsync(fd)
    finally:
        try:os.unlink(temporary,dir_fd=fd)
        except FileNotFoundError:pass


def marker(state,tasks):
    value=decoded(read_regular(state,MARKER,REGISTRY_LIMIT))
    if not isinstance(value,dict) or type(value.get('version')) is not int or value!=dict(version=1,tasks_root=str(Path(tasks))):
        raise ValueError('report registry initialization marker differs')


def load(state,tasks):
    marker(state,tasks)
    return registry(state,tasks)


@contextmanager
def transaction(state,tasks,initialize=False):
    with directory(tasks):pass
    with directory(state,create=initialize) as fd:
        lock=os.open('.submitted-reports.lock',os.O_WRONLY|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600,dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):raise ValueError('report registry lock is nonregular')
            fcntl.flock(lock,fcntl.LOCK_EX)
            if initialize:
                try:marker(state,tasks);known=True
                except FileNotFoundError:known=False
                try:value=registry(state,tasks)
                except FileNotFoundError:
                    if known:raise ValueError('initialized report registry lost; restore evidence, no empty reset') from None
                    value=dict(version=1,tasks_root=str(Path(tasks)),reports=[])
            else:value=load(state,tasks)
            yield value,fd
        finally:os.close(lock)


def initialize(state,tasks):
    with transaction(state,tasks,initialize=True) as (value,fd):
        save(fd,value);save(fd,dict(version=1,tasks_root=str(Path(tasks))),MARKER)


def submit(state,tasks,task,path,generation):
    if not isinstance(task,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}',task):raise ValueError('invalid report task')
    if not isinstance(generation,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}',generation):raise ValueError('invalid report generation')
    with transaction(state,tasks) as (value,fd):
        raw=read_regular(tasks,path,LIMIT);sha=digest(raw)
        rows=value['reports'];active=latest(rows);old=active.get((task,path))
        if old and old['generation']==generation and old['sha256']==sha:
            save(fd,value);return public(old)
        if len(rows)>=HISTORY_LIMIT:raise ValueError('report history full; explicit reviewed archival required')
        row=dict(task=task,path=path,generation=generation,sha256=sha,length=len(raw),revision=len(rows)+1,read_token=None,acked=False)
        row['id']=digest(encoded(identity(row)));active[(task,path)]=row
        if sum(r['length'] for r in active.values())>ACTIVE_BYTES:raise ValueError('registered reports exceed observation byte budget')
        rows.append(row);save(fd,value);return public(row)


def selected(value,report_id):
    if not isinstance(report_id,str) or not re.fullmatch('[0-9a-f]{64}',report_id):raise ValueError('exact report id required')
    rows=[r for r in latest(value['reports']).values() if r['id']==report_id]
    if len(rows)!=1:raise ValueError('report id is absent or superseded; read the current revision')
    return rows[0]


def unchanged(tasks,row):
    raw=read_regular(tasks,row['path'],LIMIT)
    if len(raw)!=row['length'] or digest(raw)!=row['sha256']:raise ValueError('report bytes changed; submit a new revision before reading/acknowledging')
    return raw


def read_report(state,tasks,report_id,deliver):
    with transaction(state,tasks) as (value,fd):
        row=selected(value,report_id);raw=unchanged(tasks,row)
        deliver(raw)  # Failed/partial output cannot mint a successful read receipt.
        unchanged(tasks,row)
        row['read_token']=secrets.token_hex(32);save(fd,value)
        return dict(id=row['id'],read_token=row['read_token'],**identity(row))


def acknowledge(state,tasks,report_id,read_token):
    with transaction(state,tasks) as (value,fd):
        row=selected(value,report_id);unchanged(tasks,row)
        if row['read_token'] is None or row['read_token']!=read_token:raise ValueError('exact successful read token required; no blanket/latest acknowledgement')
        row['acked']=True;save(fd,value)


def inventory(state,tasks):
    return [public(r) for r in latest(load(state,tasks)['reports']).values()]


def alerts(state,tasks):
    try:
        with directory(tasks):pass
    except (OSError,ValueError):return {'unread-results':('CRIT','submitted-report tasks root unavailable; report visibility unknown')}
    try:marker(state,tasks)
    except FileNotFoundError:
        try:registry(state,tasks)
        except FileNotFoundError:return {'unread-results':('WARN','submitted-report registry uninitialized; initialize and explicitly submit current reports; legacy global marker grants no acknowledgement')}
        except (OSError,ValueError,TypeError,KeyError,RecursionError):return {'unread-results':('CRIT','report registry initialization incomplete or invalid; recover without clearing submissions')}
        return {'unread-results':('CRIT','report registry initialization incomplete; repeat init without clearing submissions')}
    except (OSError,ValueError,TypeError,KeyError,RecursionError):return {'unread-results':('CRIT','submitted-report initialization marker invalid; report visibility unknown')}
    try:rows=inventory(state,tasks)
    except FileNotFoundError:return {'unread-results':('CRIT','initialized report registry lost; restore evidence, no empty reset')}
    except (OSError,ValueError,TypeError,KeyError,RecursionError):return {'unread-results':('CRIT','submitted-report registry unreadable or invalid; report visibility unknown')}
    unread=[];failed=[]
    for row in rows:
        label=(row['task']+':'+row['path']+'@'+row['generation']+' ['+row['id'][:12]+']')[:200]
        try:unchanged(tasks,row)
        except (OSError,ValueError):failed.append(label);continue
        if not row['acked']:unread.append(label)
    if failed:return {'unread-results':('CRIT','registered report missing/changed/unreadable; resubmit exact current revision: '+', '.join(failed[:5]))}
    if unread:return {'unread-results':('WARN',str(len(unread))+' agent result report(s) individually unread: '+', '.join(unread[:5]))}
    return {}


def cli(args,stdout,stderr):
    names=('report_task','report_path','report_generation','report_id','report_token')
    expected={'init':set(),'list':set(),'submit':set(names[:3]),'read':{'report_id'},'ack':set(names[3:])}
    if {name for name in names if getattr(args,name) is not None}!=expected[args.reports]:
        raise ValueError('report operation requires its exact identity arguments')
    state,tasks=args.state,args.report_tasks
    if args.reports=='init':initialize(state,tasks)
    elif args.reports=='submit':print(json.dumps(submit(state,tasks,args.report_task,args.report_path,args.report_generation)),file=stdout)
    elif args.reports=='list':print(json.dumps(inventory(state,tasks)),file=stdout)
    elif args.reports=='read':
        def deliver(raw):
            text=raw.decode('utf-8')
            if stdout.write(text)!=len(text):raise OSError('short report output; no read receipt')
            stdout.flush()
        receipt=read_report(state,tasks,args.report_id,deliver)
        print(json.dumps(receipt),file=stderr)
    else:acknowledge(state,tasks,args.report_id,args.report_token)
    return 0
