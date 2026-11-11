#!/usr/bin/env python3
"""Own and reap one launch tree; pipe EOF also handles the caller's SIGKILL.

Linux subreaper adoption keeps detached grandchildren in this owned tree. psutil
checks PID reuse before signalling. No process-name matching or global killing.
"""
import ctypes
import os
import select
import signal
import subprocess
import sys
import time
import psutil


def reap_tree(child):
    owner = psutil.Process()
    deadline = time.monotonic() + 5
    while True:
        descendants = owner.children(recursive=True)
        for process in reversed(descendants):
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
        if child is not None:
            child.poll()  # reap the direct child through Popen first
        while True:
            try:
                pid, _ = os.waitpid(-1, os.WNOHANG)
                if pid == 0:
                    break
            except ChildProcessError:
                break
        if not owner.children(recursive=True):
            return
        if time.monotonic() >= deadline:
            raise RuntimeError('owned process tree did not stop')
        time.sleep(0.02)


def main():
    control = int(sys.argv[1])
    command = sys.argv[2:]
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, *([ctypes.c_ulong] * 4)]
    libc.prctl.restype = ctypes.c_int
    # Installed linux/prctl.h: PR_SET_CHILD_SUBREAPER = 36.
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), 'cannot establish child subreaper')
    stopped = False
    def stop(signum, frame):
        nonlocal stopped
        stopped = True
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(sig, stop)
    child = None
    try:
        # Parent may already have died while this interpreter was starting.
        ready, _, _ = select.select([control], [], [], 0)
        if ready and not os.read(control, 1):
            return 125
        child = subprocess.Popen(command, start_new_session=True)
        while child.poll() is None and not stopped:
            ready, _, _ = select.select([control], [], [], 0.1)
            if ready and not os.read(control, 1):
                stopped = True
        rc = child.poll()
        return 125 if stopped else rc if rc >= 0 else 128 - rc
    finally:
        reap_tree(child)
        os.close(control)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, RuntimeError, psutil.Error) as error:
        print('isolation guardian failed: ' + str(error), file=sys.stderr)
        sys.exit(125)
