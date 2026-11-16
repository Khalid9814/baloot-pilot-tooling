"""Dedicated Scope read group whose guardian survives the probe worker's death.

The existing Scope reader owns output caps, EOF, timeout and normal group reap.
This group leader keeps that exact interface, but remains alive beside its Git
child so loss of the worker cannot orphan the independently sessioned read.
"""
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time


def supervise(parent,argv):
    from scope_production.git_reads import allowed,DEADLINE
    script=Path(__file__).resolve().parents[1]/'pilot_git.py'
    if (type(parent) is not int or parent<=1 or os.getppid()!=parent or os.getpgrp()!=os.getpid() or
            len(argv)<4 or argv[0]!=str(script) or argv[1]!='-C' or
            not Path(argv[2]).is_absolute() or not allowed(tuple(argv[3:]))):
        raise ValueError('exact private Scope read and original worker parent required')
    deadline=time.monotonic()+DEADLINE
    def lifetime():
        while os.getppid()==parent and time.monotonic()<deadline:time.sleep(.02)
        # The guardian and all fixed pilot_git/metadata/Git children retain this
        # dedicated group. Kill the whole group even if the worker was SIGKILLed
        # and therefore cannot execute its own finally/timeout/reap path.
        os.killpg(os.getpid(),signal.SIGKILL)
    threading.Thread(target=lifetime,daemon=True).start()
    process=subprocess.Popen([sys.executable,*argv],stdin=subprocess.DEVNULL,close_fds=True)
    try:return process.wait()
    finally:
        if process.poll() is None:
            os.killpg(os.getpid(),signal.SIGKILL)


if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
    raise SystemExit(supervise(int(sys.argv[1]),sys.argv[2:]))
