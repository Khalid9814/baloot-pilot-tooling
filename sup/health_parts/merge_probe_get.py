"""Private GET broker: executable and transport are selected only by reviewed code."""
from contextlib import contextmanager
import base64
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import threading

REAL_GH='/usr/bin/gh'
REPOSITORY='Khalid9814/baloot-platform'
LIMIT=32*1024*1024


def arguments(argv):
    if not isinstance(argv,list) or any(not isinstance(x,str) for x in argv) or not argv or argv[0]!='api':
        raise ValueError('probe permits only GitHub API GET')
    flags=[];endpoint=None;i=1
    while i<len(argv):
        value=argv[i]
        if value in ('--method','-X'):
            i+=1
            if i==len(argv) or argv[i]!='GET':raise ValueError('probe forbids GitHub mutations')
        elif value in ('--paginate','--slurp','--include'):flags.append(value)
        elif value=='--jq':
            i+=1
            if i==len(argv):raise ValueError('missing read projection')
            flags.extend(['--jq',argv[i]])
        elif (endpoint is None and re.fullmatch(r'repos/'+REPOSITORY+r'/[A-Za-z0-9_./?=&+-]+',value) and '..' not in value):endpoint=value
        else:raise ValueError('unknown/foreign probe API argument')
        i+=1
    route=(endpoint or '').removeprefix('repos/'+REPOSITORY+'/').split('?',1)[0]
    if not re.fullmatch(r'(?:pulls(?:/[1-9][0-9]*(?:/(?:files|comments|reviews))?)?|issues/(?:[1-9][0-9]*/comments|comments/[1-9][0-9]*)|branches/main|rules/branches/main|commits/[0-9a-f]{40}/(?:check-runs|statuses)|actions/(?:runs(?:/[1-9][0-9]*(?:/attempts/[1-9][0-9]*/jobs)?)?|jobs/[1-9][0-9]*))',route):
        raise ValueError('unsupported GET evidence endpoint')
    return ['api','--hostname','github.com','--method','GET',endpoint,*flags]


def log(directory,value):
    raw=(json.dumps(value,sort_keys=True)+'\n').encode()
    fd=os.open(Path(directory)/'transport.jsonl',os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        if os.write(fd,raw)!=len(raw):raise ValueError('incomplete probe transport log')
        os.fsync(fd)
    finally:os.close(fd)


def receive(connection,limit):
    def exact(count):
        data=bytearray()
        while len(data)<count:
            part=connection.recv(min(65536,count-len(data)))
            if not part:raise ValueError('incomplete GET broker frame')
            data.extend(part)
        return bytes(data)
    size=int.from_bytes(exact(8),'big')
    if size>limit:raise ValueError('GET broker frame exceeds bound')
    return json.loads(exact(size))


def send(connection,value):
    raw=json.dumps(value,separators=(',',':')).encode()
    connection.sendall(len(raw).to_bytes(8,'big')+raw)


@contextmanager
def broker(directory,env):
    """Only the trusted worker creates this service; client input is argv data."""
    from health_parts.merge_rollout_contract import digest
    from health_parts.merge_probe_process import bounded
    directory=Path(directory);server=socket.socket(socket.AF_UNIX);server.bind(str(directory/'get.sock'))
    (directory/'get.sock').chmod(0o600);server.listen();server.settimeout(.2)
    stopped=threading.Event();popen=subprocess.Popen;count=0
    def execute(request):
        nonlocal count
        argv=arguments(request);count+=1
        if count>500:raise ValueError('probe GET budget exhausted')
        result=bounded([REAL_GH,*argv],env=env,cwd=directory,timeout=120,limit=LIMIT,popen=popen,cancel=stopped.is_set,
            record=lambda value:log(directory,value))
        log(directory,dict(kind='GET',args_sha256=digest(json.dumps(argv).encode()),rc=result.returncode,
                           stdout=digest(result.stdout),stderr=digest(result.stderr)))
        return result
    def get(suffix):
        result=execute(['api','repos/'+REPOSITORY+'/'+suffix])
        if result.returncode:raise ValueError('installed-plan REST read failed')
        return json.loads(result.stdout)
    def serve():
        while not stopped.is_set():
            try:connection,_=server.accept()
            except socket.timeout:continue
            except OSError:break
            with connection:
                connection.settimeout(130)
                try:
                    request=receive(connection,65536)
                    from health_parts.merge_probe_reads import classify,request as read
                    if classify(request) is not None:
                        rc,stdout,stderr=0,read(request,get),b''
                    else:
                        result=execute(request)
                        rc,stdout,stderr=result.returncode,result.stdout,result.stderr
                    send(connection,dict(rc=rc,stdout=base64.b64encode(stdout).decode(),stderr=base64.b64encode(stderr).decode()))
                except BaseException:
                    log(directory,dict(kind='refused-api'))
                    try:send(connection,dict(rc=97,stdout='',stderr=base64.b64encode(b'probe GET refused').decode()))
                    except OSError:pass
    thread=threading.Thread(target=serve,daemon=True);thread.start()
    try:yield
    finally:
        stopped.set();server.close()
        thread.join(2)
        if thread.is_alive():raise ValueError('GET broker did not terminate')
        (directory/'get.sock').unlink()


def client(directory,argv):
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(130);connection.connect(str(Path(directory)/'get.sock'))
        send(connection,argv);value=receive(connection,3*LIMIT)
    return value['rc'],base64.b64decode(value['stdout'],validate=True),base64.b64decode(value['stderr'],validate=True)
