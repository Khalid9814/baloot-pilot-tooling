#!/usr/bin/env python3
"""Own and reap one launch tree; pipe EOF also handles the caller's SIGKILL.

Linux subreaper adoption keeps detached grandchildren in this owned tree. psutil
checks PID reuse before signalling. No process-name matching or global killing.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import ctypes
import os
import select
import signal
import subprocess
import sys
import time
import importlib
from pathlib import Path

psutil = None


def proc_identity(pid):
    # stat comm can contain spaces and parentheses; fields after the last ')'
    # begin with state (field 3), ppid (4), and starttime (22).
    fields = Path('/proc/%s/stat' % pid).read_text().rsplit(')', 1)[1].split()
    return int(fields[1]), fields[19]


def proc_descendants():
    rows = {}
    for entry in Path('/proc').iterdir():
        if entry.name.isdecimal():
            try: rows[int(entry.name)] = proc_identity(int(entry.name))
            except (OSError, ValueError, IndexError): pass
    owned = {os.getpid()}; result = []
    while True:
        added = [(pid,start) for pid,(parent,start) in rows.items()
                 if parent in owned and pid not in owned]
        if not added: return result
        owned.update(pid for pid,start in added); result.extend(added)


def reap_proc_tree(child):
    if not hasattr(os, 'pidfd_open') or not hasattr(signal, 'pidfd_send_signal'):
        raise RuntimeError('shadow proc fallback requires Linux pidfd support')
    deadline = time.monotonic() + 5
    while True:
        for pid,start in reversed(proc_descendants()):
            fd = None
            try:
                fd = os.pidfd_open(pid)
                if proc_identity(pid)[1] == start:
                    signal.pidfd_send_signal(fd, signal.SIGKILL)
            except ProcessLookupError: pass
            except FileNotFoundError: pass
            finally:
                if fd is not None: os.close(fd)
        if child is not None: child.poll()
        while True:
            try:
                pid,_ = os.waitpid(-1, os.WNOHANG)
                if pid == 0: break
            except ChildProcessError: break
        if not proc_descendants(): return
        if time.monotonic() >= deadline: raise RuntimeError('owned shadow process tree did not stop')
        time.sleep(0.02)


def reap_tree(child):
    if psutil is None:
        return reap_proc_tree(child)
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
    global psutil
    args = sys.argv[1:]
    shadow = args[:1] == ['--shadow']
    if shadow: args = args[1:]
    try:
        psutil = importlib.import_module('psutil')
    except ImportError:
        if not shadow:
            raise RuntimeError('required Python dependency unavailable: psutil')
    control = int(args[0])
    command = args[1:]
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
    except Exception as error:
        print('isolation guardian failed: ' + str(error), file=sys.stderr)
        sys.exit(125)
