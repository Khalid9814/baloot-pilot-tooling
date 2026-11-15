"""Filesystem-first host boundary; Git plumbing below never recurses into submodules."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import os
from pathlib import Path
import subprocess
import selectors
import time
import stat
import locale


def worktree(cwd=None, explicit=None):
    if explicit:
        return Path(explicit).resolve(strict=True)
    here = Path(cwd or os.getcwd()).resolve(strict=True)
    for root in (here, *here.parents):
        dotgit = root / '.git'
        # Managed sandboxes create empty read-only .git placeholders. Git itself
        # does not recognize those as repositories; do not scan their parents.
        if dotgit.is_file() or dotgit.is_symlink() or (dotgit.is_dir() and
                (os.path.lexists(dotgit / 'HEAD') or os.path.lexists(dotgit / 'config'))):
            return root
    return None


def refuse_nested(root):
    if root is None:
        return
    def failed(error):
        raise ValueError('cannot inspect worktree: ' + str(error))
    for parent, dirs, files in os.walk(root, followlinks=False, onerror=failed):
        if Path(parent) == root:
            if '.git' in dirs:
                dirs.remove('.git')
        elif '.git' in dirs or '.git' in files:
            raise ValueError('nested .git refused: ' + str(Path(parent) / '.git'))


# Inventory size is deliberately unlimited: only a seven-byte mode prefix is
# retained per NUL record. These fixed plumbing commands never launch hooks.
INSPECTION_TIMEOUT = 120
INSPECTION_CHUNK = 65536
REF_BYTES = 65536
METADATA_BYTES = 1024 * 1024


class _Modes:
    def __init__(self):
        self.prefix = b''
        self.found = False

    def feed(self, data):
        for index, part in enumerate(data.split(b'\0')):
            if index:
                self.prefix = b''
            self.prefix += part[:7 - len(self.prefix)]
            self.found |= self.prefix == b'160000 '


def _stream(argv, env, *, capture=False, output_limit=None, retain_stderr=False):
    """Drain fixed Git plumbing with bounded memory and a finite deadline."""
    process = subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               close_fds=True)
    # Keep the inherited process group: a Scope caller's group kill must also
    # reach this Git process. No session escape, hooks, or descendant work here.
    deadline = time.monotonic() + INSPECTION_TIMEOUT
    output = bytearray()
    errors = bytearray()
    limit = REF_BYTES if output_limit is None else output_limit
    modes = _Modes()
    complete = False
    try:
        with selectors.DefaultSelector() as selector:
            for pipe in (process.stdout, process.stderr):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ)
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError('repository inspection timed out')
                for key, _ in selector.select(remaining):
                    data = os.read(key.fd, INSPECTION_CHUNK)
                    if not data:
                        selector.unregister(key.fileobj)
                    elif key.fileobj is process.stdout:
                        if capture:
                            if len(output) + len(data) > limit:
                                raise ValueError('repository metadata exceeds inspection bound')
                            output.extend(data)
                        else:
                            modes.feed(data)
                    elif retain_stderr:
                        if len(errors) + len(data) > REF_BYTES:
                            raise ValueError('repository diagnostics exceed inspection bound')
                        errors.extend(data)
                    # Inventory diagnostics are drained without retention.
            try:
                rc = process.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired as error:
                raise ValueError('repository inspection timed out') from error
            complete = True
            return rc, bytes(output), modes.found, bytes(errors)
    finally:
        if not complete:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()


def _inspect(argv, env, *, capture=False):
    return _stream(argv, env, capture=capture)[:3]


def run_metadata(argv, *, env, text=False, capture_output=False, stdout=None, stderr=None,
                 output_limit=None):
    """Only pilot_git's fixed metadata calls; retain their rc/text semantics."""
    if stdout not in (None, subprocess.PIPE) or stderr not in (None, subprocess.PIPE):
        raise ValueError('unsupported Git metadata output destination')
    rc, output, _, errors = _stream(argv, env, capture=True,
                                  output_limit=METADATA_BYTES if output_limit is None else output_limit,
                                  retain_stderr=True)
    if text:
        # Match subprocess text=True universal newline handling.
        output = output.decode(locale.getpreferredencoding(False)).replace('\r\n', '\n').replace('\r', '\n')
        errors = errors.decode(locale.getpreferredencoding(False)).replace('\r\n', '\n').replace('\r', '\n')
    return subprocess.CompletedProcess(argv, rc, output, errors)


def read_metadata(path, limit=METADATA_BYTES):
    """Finite regular-file read; preserve each caller's existing symlink rule."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError('Git metadata is not a regular file')
        result = bytearray()
        while len(result) <= limit:
            chunk = os.read(fd, min(65536, limit + 1 - len(result)))
            if not chunk:
                return bytes(result)
            result.extend(chunk)
        raise ValueError('Git metadata exceeds inspection bound')
    finally:
        os.close(fd)


def refuse_gitlinks(prefix, safe, env, root):
    if root is None:
        return
    # ls-files --stage reads the index without visiting worktree contents or
    # invoking filters; ls-tree reads objects and never enters a submodule.
    for args in (['ls-files', '--stage', '-z', '--', ':/'], ['ls-tree', '--full-tree', '-r', '-z', 'HEAD']):
        rc, _, gitlink = _inspect(['/usr/bin/git', *prefix, *safe, *args], env)
        if rc:
            if args[0] == 'ls-tree':
                unborn, ref, _ = _inspect(['/usr/bin/git', *prefix, *safe, 'symbolic-ref', '-q', 'HEAD'],
                                          env, capture=True)
                missing = _inspect(['/usr/bin/git', *prefix, *safe, 'show-ref', '--verify', '--quiet', ref.decode().strip()],
                                   env)[0] if unborn == 0 else None
                if missing == 1:
                    continue
            raise ValueError('cannot inspect repository index/HEAD')
        if gitlink:
            raise ValueError('mode 160000 gitlink refused')
