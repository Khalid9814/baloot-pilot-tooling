"""Pin explicit prep/baloot shell closures before source/state/network actions.

Loaded from digest-checked bytes by prep.sh. No directory glob or live fallback.
Existing external shell sources are relocated only in the private snapshot.
"""
import hashlib
import fcntl
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time


def process_references(proc=Path('/proc'), *, require_complete=False):
    """Same-UID cmdline, exported environment, cwd and open fds protect children.

    In particular BALOOT_SNAPSHOT/PREP_SOURCE_ROOT survive a worker's exit in
    its children. Read each field independently: an unrelated nondumpable
    process must not suppress retirement (its leases still exclude deletion).
    No process payloads are logged. Other users cannot enter our 0500 closures.
    """
    references = []
    for process in proc.iterdir():
        if not process.name.isdecimal():
            continue
        try:
            # Nondumpable same-UID children can have root-owned /proc entries.
            # Read kernel credential IDs rather than infer them from procfs uid.
            status = (process / 'status').read_text()
            credentials = next(line.split()[1:] for line in status.splitlines()
                               if line.startswith('Uid:'))
            if str(os.getuid()) not in credentials:
                continue
            for name in ('cmdline', 'environ'):
                try:
                    references.append((process / name).read_bytes())
                except OSError:
                    if require_complete:
                        raise
                    continue  # exited or unreadable; retain other evidence
            links = [process / 'cwd']
            try:
                links.extend((process / 'fd').iterdir())
            except OSError:
                if require_complete:
                    raise
                pass
            for link in links:
                try:
                    references.append(os.fsencode(os.readlink(link)))
                except FileNotFoundError:
                    # fd enumeration itself can create a transient descriptor
                    # in /proc/self/fd. A closed fd is no longer a holder;
                    # permission failures remain unknown in strict mode.
                    if require_complete and link.parent.name != 'fd' and process.exists():
                        raise
                except OSError:
                    if require_complete:
                        raise
                    pass  # closed, exited or unreadable; lease is independent
        except (OSError, StopIteration):
            if require_complete:
                raise OSError('incomplete process inventory')
            continue
    return references


def retire_snapshots(root=None, age=1440 * 60, now=None):
    """Best-effort retirement of old direct-child, same-owner closures only.

    Workers hold an inherited shared flock on the directory; deletion takes exclusive
    nonblocking flock. Readable /proc references additionally protect pre-lease
    workers and children that closed the descriptor. An undecidable candidate
    (failed open/lock/validation/removal) is kept without blocking other candidates.
    Legacy regular files use a complete process inventory plus an exclusive
    lease; missing liveness evidence retains them. resource_lifetime.sweep
    covers different resource prefixes.
    """
    try:
        root = Path(root or tempfile.gettempdir()).resolve(strict=True)
        now = time.time() if now is None else now
        references = process_references()
        legacy_references = None
        legacy_scanned = False
        for path in root.iterdir():
            try:
                info = path.lstat()
                if (not path.name.startswith('baloot-snap-')
                        or info.st_uid != os.getuid()
                        or now - info.st_mtime <= age):
                    continue
                if stat.S_ISREG(info.st_mode):
                    # Only legacy files need the strict scan. Directory leases
                    # retain their independent tolerant inventory contract.
                    if not legacy_scanned:
                        legacy_scanned = True
                        try:
                            legacy_references = process_references(require_complete=True)
                        except OSError:
                            legacy_references = None
                    retire_legacy_file(path, info, legacy_references)
                    continue
                if not stat.S_ISDIR(info.st_mode):
                    continue
                if any(os.fsencode(path) in reference for reference in references):
                    continue
                # Lock the directory itself, whose inode survives partial rmtree
                # failures. A later sweep can retry even if prep.sh was removed.
                fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    member = os.fstat(fd)
                    if not stat.S_ISDIR(member.st_mode) or member.st_uid != os.getuid():
                        continue
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    # Refuse the entire tree if it contains links or foreign
                    # entries. fwalk/fchmod never follow a child symlink.
                    directories = []
                    for directory, dirs, files, dirfd in os.fwalk(path, follow_symlinks=False):
                        for name in dirs + files:
                            child = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
                            if child.st_uid != os.getuid() or not (
                                    stat.S_ISREG(child.st_mode) or stat.S_ISDIR(child.st_mode)):
                                raise ValueError('unsafe snapshot member')
                        directories.append(directory)
                    current = path.lstat()
                    if (current.st_dev, current.st_ino, current.st_uid, current.st_mode, current.st_mtime_ns) != (
                            info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_mtime_ns):
                        continue
                    for directory in directories:
                        dirfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                        try:
                            os.fchmod(dirfd, 0o700)
                        finally:
                            os.close(dirfd)
                    shutil.rmtree(path)
                finally:
                    os.close(fd)
            except (OSError, ValueError):
                continue
    except Exception:
        # Cleanup must never turn a valid run into an availability failure.
        return


def retire_legacy_file(path, info, references):
    """Only retire an old same-owner regular file with decidable liveness."""
    if references is None or any(os.fsencode(path) in ref for ref in references):
        return
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        identity = lambda st: (st.st_dev, st.st_ino, st.st_uid, st.st_mode, st.st_mtime_ns)
        if identity(os.fstat(fd)) != identity(info) or identity(path.lstat()) != identity(info):
            return
        path.unlink()
    finally:
        os.close(fd)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def pin(entry, manifest_raw, origin=None):
    entry = Path(entry).resolve(strict=True)
    root = entry.parent
    # The existing worker materializer relocates four code prefixes in .py/.sh.
    # The entry carries its relocated origin as a literal (never an env override),
    # and retains it when copied to /tmp. Hash canonical bytes, execute local bytes.
    canonical = '/home/khalid/work/' + 'baloot-autopilot3'
    origin = str(origin or canonical)
    pairs = []
    if origin != canonical:
        base = Path(origin).parent
        if (Path(origin).name != 'baloot-autopilot3'
                or base.parent.name != '.ap3-generations'
                or len(base.name) != 64 or any(c not in '0123456789abcdef' for c in base.name)):
            raise ValueError('invalid worker code origin')
        for relative in ('baloot-autopilot3', 'codex-tasks/devtools',
                         'codex-tasks/conductor', 'codex-tasks/localci'):
            pairs.append((('/home/khalid/work/' + relative).encode(),
                          str(base / relative).encode()))
    def canonical_bytes(raw):
        canonical_raw = raw
        for old, relocated in pairs:
            canonical_raw = canonical_raw.replace(relocated, old)
        expected = canonical_raw
        for old, relocated in pairs:
            # Exact existing materialize() rule: host state aliases stay put.
            pattern = re.escape(old) + rb'(?!/(?:baloot-state|baloot-runs|baloot-log\.txt)(?:[/"\' ]|$))'
            expected = re.sub(pattern, lambda _: relocated, expected)
        if expected != raw:
            raise ValueError('partial or invalid worker relocation')
        return canonical_raw
    def local_source(old):
        raw = old.encode()
        for canonical_path, relocated in pairs:
            raw = raw.replace(canonical_path, relocated)
        return raw
    manifest = json.loads(manifest_raw)
    # Both entrypoints use this one bootstrap and retirement implementation.
    entry_name = manifest.get('entry', 'prep.sh')
    closure_path = {'prep.sh': 'sup/prep/closure.json',
                    'baloot.sh': 'sup/baloot/closure.json'}[entry_name]
    paths = {entry_name: entry.read_bytes(), closure_path: manifest_raw}
    for name, expected in manifest['files'].items():
        path = root / name
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode) or not mode & 0o444:
            raise ValueError('missing/unreadable regular closure member: ' + name)
        raw = path.read_bytes()
        if os.environ.get('BALOOT_SNAPSHOT') == str(entry):
            for old, new in reversed(manifest['source_wiring'].get(name, [])):
                raw = raw.replace(new.encode(), local_source(old))
        if digest(canonical_bytes(raw)) != expected:
            raise ValueError('closure digest mismatch: ' + name)
        paths[name] = raw
    # Only snapshot copies of the legacy helper sources receive these audited
    # path relocations. D remains the original state/code identity everywhere else.
    for name, edits in manifest['source_wiring'].items():
        for old, new in edits:
            if local_source(old) not in paths[name]:
                raise ValueError('missing source wiring: ' + name)
            paths[name] = paths[name].replace(local_source(old), new.encode())
    for name, raw in paths.items():
        if name.endswith('.sh'):
            result = subprocess.run(['bash', '-n'], input=raw, capture_output=True)
            if result.returncode:
                raise ValueError('invalid shell closure member: ' + name)
    if entry.read_bytes() != paths[entry_name]:
        raise ValueError('entry changed while pinning')
    retire_snapshots()
    # A valid private snapshot is already immutable to ordinary accidental edits.
    # Revalidate all bytes on every re-entry, even if the marker was supplied.
    if (os.environ.get('BALOOT_SNAPSHOT') == str(entry)
            and root.name.startswith('baloot-snap-')
            and root.parent == Path(tempfile.gettempdir()).resolve()
            and root.stat().st_uid == os.getuid()
            and not root.stat().st_mode & 0o222
            and all(not path.stat().st_mode & 0o222 for path in root.rglob('*'))):
        return str(root)
    dest = Path(tempfile.mkdtemp(prefix='baloot-snap-'))
    try:
        for name, raw in paths.items():
            path = dest / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            path.chmod(0o400)
        for path in sorted(dest.rglob('*'), reverse=True):
            if path.is_dir():
                path.chmod(0o500)
        dest.chmod(0o500)
    except BaseException:
        # Restore directory permissions solely to clean this failed private copy.
        for path in dest.rglob('*'):
            if path.is_dir():
                path.chmod(0o700)
        dest.chmod(0o700)
        shutil.rmtree(dest)
        raise
    return str(dest)


if __name__ == '__main__':
    if sys.argv[1:] == ['--retire']:
        retire_snapshots('/tmp')  # The legacy guard always creates files here.
        sys.exit(0)
    try:
        print(pin(sys.argv[1], manifest_raw, sys.argv[2]))
    except Exception as error:
        print('prep snapshot refused: ' + str(error), file=sys.stderr)
        sys.exit(1)
