"""Hosted test controller holds its actual complete code root, never a fake pin.

Read-only SH custody on the test executable's original source directory. The
real profile/actor/capability verifiers still execute and observe this process.
No descriptor is forwarded into an external writer or model.
"""
import fcntl
import os
from pathlib import Path
from unittest.mock import patch


def hold(case):
    root=Path(__file__).resolve().parents[2]
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
    case.addCleanup(os.close,fd)
    fcntl.flock(fd,fcntl.LOCK_SH)
    environment=patch.dict(os.environ,BALOOT2_SHADOW='0',TASK_PRODUCER_SOURCE_FD=str(fd))
    environment.start();case.addCleanup(environment.stop)
    return fd
