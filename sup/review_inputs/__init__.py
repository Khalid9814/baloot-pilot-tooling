"""Bounded descriptor capture for review evidence inputs."""
import os
import re
import stat
from pathlib import Path


def capture(path, limit, refusal, *, state=None, attempt=None):
    """Capture one regular-file leaf, without following it, up to limit bytes."""
    path = Path(path)
    dir_fd = None
    state_fd = None
    fd = None
    try:
        os.fspath(path).encode('utf-8')
        if state is None:
            dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
            leaf = path.name
        else:
            if not isinstance(attempt, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', attempt):
                raise ValueError(refusal)
            os.fspath(Path(state)).encode('utf-8')
            state_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY)
            # This directory component is intentionally no-follow.
            dir_fd = os.open('review-deployments', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                             dir_fd=state_fd)
            leaf = attempt + '.json'
        fd = os.open(leaf, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=dir_fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError(refusal)
        chunks = []
        remaining = limit + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b''.join(chunks)
        if len(raw) > limit:
            raise ValueError(refusal)
        return raw
    except ValueError as error:
        if str(error) == refusal:
            raise
        raise ValueError(refusal) from error
    except (OSError, UnicodeError, TypeError) as error:
        raise ValueError(refusal) from error
    finally:
        for opened in (fd, dir_fd, state_fd):
            if opened is not None:
                try:
                    os.close(opened)
                except OSError:
                    pass
