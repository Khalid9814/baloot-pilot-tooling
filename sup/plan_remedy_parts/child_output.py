"""Retain complete child output and publish bounded operational diagnostics."""
import hashlib
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile


def retain(state,source):
    directory=Path(state)/'plan-remedy-child-output'
    if directory.is_symlink():raise ValueError('symlink child output directory')
    directory.mkdir(mode=0o700,parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix='.child-output-',dir=directory)
    digest=hashlib.sha256();size=0;preview=bytearray();ending=bytearray();lines=0;tail=bytearray()
    try:
        with os.fdopen(fd,'wb') as target:
            source.seek(0)
            while True:
                chunk=source.read(65536)
                if not chunk:break
                target.write(chunk);digest.update(chunk);size+=len(chunk)
                if len(preview)<8192:preview.extend(chunk[:8192-len(preview)])
                ending.extend(chunk)
                if len(ending)>8192:del ending[:-8192]
                tail.extend(chunk);lines+=tail.count(b'\n');tail=tail.rsplit(b'\n',1)[-1]
            if tail:lines+=1
            target.flush();os.fsync(target.fileno())
        sha=digest.hexdigest();artifact=directory/(sha+'.log')
        if artifact.exists():
            if artifact.is_symlink() or not artifact.is_file() or artifact.stat().st_size!=size:
                raise ValueError('retained child output digest path differs')
            check=hashlib.sha256()
            with artifact.open('rb') as saved:
                for chunk in iter(lambda:saved.read(65536),b''):check.update(chunk)
            if check.hexdigest()!=sha:raise ValueError('retained child output content differs')
        else:
            try:os.link(tmp,artifact)
            except FileExistsError:
                if artifact.is_symlink() or not artifact.is_file() or artifact.stat().st_size!=size:
                    raise ValueError('concurrent child output digest path differs')
        dfd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(dfd)
        finally:os.close(dfd)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    text=preview.decode('utf-8','replace').replace('\r','')
    if size>len(preview):text+='\n…tail of retained child output…\n'+ending.decode('utf-8','replace')
    text=re.sub(r'/tmp/[^\s\'\"]+','<temporary-path>',text)
    return dict(path=artifact.relative_to(Path(state)).as_posix(),sha256=sha,
                bytes=size,lines=lines),text


def run_child(command,env,fd,root,sid,timeout,*,state=None,logger):
    # Keep the reservation held while killing/reaping and retaining output.
    with tempfile.TemporaryFile(mode='w+b') as output:
        child=subprocess.Popen(command,env=env,stdout=output,stderr=subprocess.STDOUT,
                               pass_fds=(fd,),start_new_session=True)
        try:rc=child.wait(timeout=timeout)
        except BaseException:
            os.killpg(child.pid,signal.SIGKILL);child.wait();raise
        finally:
            evidence,preview=retain(state or root,output)
            status='result' if child.returncode==0 else 'failure'
            excerpt='; preview: '+preview[-3500:].replace('\n',' | ') if child.returncode and preview else ''
            logger(root,sid,f'child diagnostic {status}: {evidence["bytes"]} bytes/{evidence["lines"]} lines; '
                   f'sha256={evidence["sha256"]}; details={evidence["path"]}{excerpt}')
    return rc
