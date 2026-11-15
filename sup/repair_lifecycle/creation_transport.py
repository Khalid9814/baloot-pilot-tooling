"""One bounded actual gh create, followed by an independently read exact PR."""
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import tempfile
import time
from .creation_records import REPO
from .records import digest


def command(argv, *, limit=1024 * 1024, seconds=40):
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, start_new_session=True)
    selector=None; succeeded=False
    try:
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ, 'out')
        selector.register(process.stderr, selectors.EVENT_READ, 'err')
        streams = {'out': bytearray(), 'err': bytearray()}; deadline = time.monotonic() + seconds
        while selector.get_map():
            remaining = deadline - time.monotonic()
            if remaining <= 0: raise ValueError('creation provider command timed out; outcome unproved')
            for key, _ in selector.select(min(remaining, 0.25)):
                chunk = os.read(key.fileobj.fileno(), 65536)
                if not chunk: selector.unregister(key.fileobj); continue
                streams[key.data].extend(chunk)
                if len(streams[key.data]) > (limit if key.data == 'out' else 16384):
                    raise ValueError('creation provider response exceeds byte limit; outcome unproved')
        code = process.wait(timeout=max(0.01, deadline - time.monotonic()))
        if code != 0: raise ValueError('creation provider command did not prove success')
        succeeded=True
        return bytes(streams['out'])
    finally:
        try:
            if not succeeded:
                # A dead leader can leave live descendants holding these pipes.
                # Every failure kills the owned session group, even after poll
                # reports a terminal leader. A successful call never signals it.
                import signal
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
                try: process.wait(timeout=1)
                except subprocess.TimeoutExpired as error:
                    raise ValueError('creation provider cleanup unresolved; preserve intent') from error
        finally:
            try:
                if selector is not None:selector.close()
            finally:
                process.stdout.close(); process.stderr.close()


def cache_path():
    # ghwrap.sh's established per-uid cache, not a caller-provided directory.
    return Path('/tmp') / ('ghcache-' + str(os.getuid()))


def before_call(state, operation, *, write=False):
    # Retain ghwrap's metadata-only, best-effort accounting in the selected
    # private/central state, rather than its historical hard-coded log root.
    import stat
    role=os.environ.get('GH_ROLE','repair-creation')
    if re.fullmatch('[A-Za-z0-9._/-]{1,80}',role) is None:role='repair-creation'
    try:
        fd=os.open(Path(state)/'gh-calls.log',os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
        try:
            if stat.S_ISREG(os.fstat(fd).st_mode):
                os.write(fd,f'{int(time.time())} khalidWorks {role}/creation {operation}\n'.encode())
        finally:os.close(fd)
    except OSError:pass
    if write:
        # Preserve the original write invalidation, narrowed to its exact owned
        # directory. Unknown/symlink cache custody blocks, never deletes it.
        cache=cache_path()
        try:identity=cache.lstat()
        except FileNotFoundError:return
        if not stat.S_ISDIR(identity.st_mode) or identity.st_uid!=os.getuid():
            raise ValueError('unsafe shared gh cache; creation not sent')
        import shutil
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ValueError('safe shared gh cache invalidation unavailable')
        shutil.rmtree(cache)


def create(state, req):
    root = Path(state) / 'pr-creations'
    with tempfile.TemporaryDirectory(dir=root, prefix='.create-body-') as tmp:
        body = Path(tmp) / 'body.md'
        with body.open('wb') as stream:
            stream.write(req['body'].encode()); stream.flush(); os.fsync(stream.fileno())
        argv = ['gh', 'pr', 'create', '--repo', REPO, '--head', req['branch'], '--base', req['base'],
                '--draft', '--title', req['title'], '--body-file', str(body)]
        for label in req['labels']: argv += ['--label', label]
        before_call(state,'pr create',write=True)
        raw = command(argv, limit=4096)
    text = raw.decode().strip()
    match = re.fullmatch(r'https://github\.com/' + re.escape(REPO) + r'/pull/([1-9][0-9]{0,9})', text)
    if match is None: raise ValueError('create response has no exact PR URL; outcome unproved')
    return dict(schema='gh-pr-create-result/v1', exit_code=0, number=int(match[1]), url=text,
                stdout=raw.hex(),stdout_sha256=hashlib.sha256(raw).hexdigest(),request_sha256=digest(req))


def identity(raw, req, pr):
    value = json.loads(raw)
    if not isinstance(value,dict):raise ValueError('provider PR object required')
    head=value.get('head');base=value.get('base')
    if (not isinstance(head,dict) or not isinstance(base,dict) or
            not isinstance(head.get('repo'),dict) or not isinstance(base.get('repo'),dict)):
        raise ValueError('provider repository objects required')
    if (type(value.get('number')) is not int or value['number'] != pr or
            value.get('html_url') != f'https://github.com/{REPO}/pull/{pr}' or
            value.get('state') != 'open' or value.get('merged_at') is not None or
            value.get('head', {}).get('sha') != req['head'] or value['head'].get('ref') != req['branch'] or
            value['head'].get('repo', {}).get('full_name') != REPO or
            value.get('base', {}).get('ref') != req['base'] or value['base'].get('repo', {}).get('full_name') != REPO):
        raise ValueError('created PR exact repository/head/branch/base/open identity differs')
    return dict(number=pr, url=value['html_url'], repo=REPO, head=req['head'], branch=req['branch'], base=req['base'], state='open')


def observe(req, pr, state=None):
    if state is not None:before_call(state,'api repos/'+REPO+'/pulls/'+str(pr))
    raw = command(['gh', 'api', f'repos/{REPO}/pulls/{pr}'])
    return dict(raw=raw.hex(), sha256=hashlib.sha256(raw).hexdigest(), identity=identity(raw, req, pr))


def created(row):
    record=row.get('command_receipt',{})
    if not isinstance(record,dict):raise ValueError('actual create command receipt required')
    pr=record.get('number')
    if type(pr) is not int or not 1<=pr<=9999999999:raise ValueError('exact positive created PR number required')
    url=f'https://github.com/{REPO}/pull/{pr}'
    raw=bytes.fromhex(record.get('stdout',''))
    if (record.get('schema')!='gh-pr-create-result/v1' or type(record.get('exit_code')) is not int or record['exit_code']!=0 or
            record.get('url')!=url or raw.decode().strip()!=url or len(raw)>4096 or
            hashlib.sha256(raw).hexdigest()!=record.get('stdout_sha256') or
            record.get('request_sha256')!=digest(row['request'])):
        raise ValueError('actual successful create command receipt required')
    return pr


def verify(row):
    pr=created(row)
    get=row.get('provider_receipt',{})
    if not isinstance(get,dict):raise ValueError('exact provider receipt required')
    raw=bytes.fromhex(get.get('raw',''))
    if (hashlib.sha256(raw).hexdigest()!=get.get('sha256') or
            identity(raw,row['request'],pr)!=get.get('identity')):
        raise ValueError('exact provider read receipt differs')
    return pr
