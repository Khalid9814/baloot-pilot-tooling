"""Bounded private spooling for the closed, trusted probe child graph."""
import hashlib
import math
import os
import subprocess
import tempfile
import time

LIMIT=32*1024*1024
POPEN=subprocess.Popen


def bounded(argv,*,env,cwd,timeout,record,limit=None,text=False,check=False,popen=None,cancel=None):
    """No inherited output pipes, stdin, descriptor forwarding or raw diagnostics."""
    limit=LIMIT if limit is None else limit
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or timeout<=0 or type(limit) is not int or limit<=0:
        raise ValueError('invalid child execution bound')
    with tempfile.TemporaryFile(dir=cwd) as out,tempfile.TemporaryFile(dir=cwd) as err:
        process=None;failure=None;deadline=time.monotonic()+timeout
        try:
            process=(popen or POPEN)(argv,stdin=subprocess.DEVNULL,stdout=out,stderr=err,env=env,cwd=cwd,close_fds=True)
            while True:
                if cancel is not None and cancel():raise ValueError('probe child cancelled')
                if max(os.fstat(out.fileno()).st_size,os.fstat(err.fileno()).st_size)>limit:
                    raise ValueError('probe child output bound exceeded')
                if time.monotonic()>=deadline:raise subprocess.TimeoutExpired(argv,timeout)
                if process.poll() is not None:break
                time.sleep(.01)
        except BaseException as error:failure=error
        finally:
            if process is not None and process.poll() is None:process.kill();process.wait()
            def fingerprint(stream):
                stream.seek(0);raw=stream.read(limit+1);size=os.fstat(stream.fileno()).st_size
                return dict(bytes=size,captured_bytes=len(raw),truncated=size>len(raw),sha256=hashlib.sha256(raw).hexdigest())
            stdout_proof,stderr_proof=fingerprint(out),fingerprint(err)
            if max(stdout_proof['bytes'],stderr_proof['bytes'])>limit and failure is None:
                failure=ValueError('probe child output bound exceeded')
            evidence=dict(kind='refused-output' if failure else 'child-output',
                rc=process.returncode if process is not None else None,stdout=stdout_proof,stderr=stderr_proof)
            record(evidence)
        if failure:raise failure
        out.seek(0);err.seek(0);stdout=out.read(limit+1);stderr=err.read(limit+1)
        if max(len(stdout),len(stderr))>limit:raise ValueError('probe child output changed after reaping')
    if text:
        stdout=stdout.decode().replace('\r\n','\n').replace('\r','\n')
        stderr=stderr.decode().replace('\r\n','\n').replace('\r','\n')
    result=subprocess.CompletedProcess(argv,process.returncode,stdout,stderr)
    if check:result.check_returncode()
    return result
