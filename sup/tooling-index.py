#!/usr/bin/env python3
"""Commit all declared tooling sources; credentials refuse the whole snapshot.

No installed secret-scanner library (2026-11-11: importlib.metadata inventory).
Use credential-format regexes, never prose keywords. Exclusions are committed as
explicit path/reason records; an already tracked file can never silently disappear.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
from contextlib import ExitStack
import fcntl
import fnmatch
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

SECRET_FORMATS = {
    'GitHub credential': r'\b(?:gh[pousr]_[A-Za-z0-9]{36,255}|github_pat_[A-Za-z0-9_]{60,255})\b',
    'OpenAI credential': r'\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{40,256}\b',
    'AWS access key': r'\b(?:AKIA|ASIA)[A-Z0-9]{16}\b',
    'PEM private key': r'-----BEGIN ((?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY)-----\r?\n(?:[A-Za-z0-9+/=]{16,128}\r?\n)+-----END \1-----',
    'JWT bearer credential': r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,}\b',
    'Slack credential': r'\bxox[baprs]-[A-Za-z0-9-]{20,}\b',
}


def secret_reason(blob):
    text = blob.decode('utf-8')  # invalid source encoding refuses the snapshot
    return next((name for name, pattern in SECRET_FORMATS.items() if re.search(pattern, text)), None)


def source_identity(info):
    return info.st_dev, info.st_ino, info.st_mode


def read_source(root, rel, expected=None):
    """Admit and read one regular inode without following replacement links."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or '..' in parts:
        raise ValueError('source requires a regular relative file: ' + rel)
    try:
        with ExitStack() as stack:
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, directory)
            for part in parts[:-1]:
                directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                    dir_fd=directory)
                stack.callback(os.close, directory)
            before = os.stat(parts[-1], dir_fd=directory, follow_symlinks=False)
            if not stat.S_ISREG(before.st_mode):
                raise ValueError('source must be a regular file: ' + rel)
            if expected is not None and source_identity(before) != source_identity(expected):
                raise ValueError('source changed since inventory: ' + rel)
            # NONBLOCK prevents a replacement FIFO from blocking even before
            # fstat can reject it; NOFOLLOW also covers a last-component swap.
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=directory)
            with os.fdopen(fd, 'rb') as source:
                opened = os.fstat(source.fileno())
                if not stat.S_ISREG(opened.st_mode):
                    raise ValueError('source must be a regular file: ' + rel)
                if source_identity(opened) != source_identity(before):
                    raise ValueError('source changed while opening: ' + rel)
                return source.read(), opened
    except OSError as exc:
        raise ValueError('regular source unavailable or changed: ' + rel) from exc


def snapshot(root, gd, message, only=None):
    with tempfile.TemporaryDirectory(prefix='tooling-index-') as directory:
        return _snapshot(root, gd, message, only, Path(directory)/'index')


def _snapshot(root, gd, message, only, private_index):
    git = ['git', '--git-dir=' + str(gd), '--work-tree=' + str(root)]
    env = dict(os.environ, GIT_INDEX_FILE=str(private_index))
    def run(*a, **kw):
        kw.setdefault('check', True)
        return subprocess.run([*git, *a], env=env, **kw)
    def publish_clean_index():
        # Only refresh an initially clean shared index, and only if it is still
        # byte-identical. Other authors' staged work survives even a success.
        if not shared_clean:return
        destination = gd/'index'; lock = gd/'index.lock'
        try:
            fd = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:return
        try:
            with os.fdopen(fd, 'wb') as stream:
                current = destination.read_bytes() if destination.exists() else None
                if current != shared_before:return
                stream.write(private_index.read_bytes()); stream.flush(); os.fsync(stream.fileno())
            os.replace(lock, destination)
        finally:
            lock.unlink(missing_ok=True)
    def verify_sources(identities):
        # Git can stage a replacement link and the original inode can be
        # restored before this check. Inspect indexed types as well as paths.
        modes = run('ls-files', '--format=%(objectmode)', capture_output=True).stdout.splitlines()
        if any(mode not in (b'100644', b'100755') for mode in modes):
            raise ValueError('indexed source must be a regular file')
        for rel, expected in identities.items():
            read_source(root, rel, expected)
    with (gd / 'tooling.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        shared = gd/'index'
        shared_before = shared.read_bytes() if shared.exists() else None
        shared_env = dict(os.environ); shared_env.pop('GIT_INDEX_FILE', None)
        shared_clean = shared_before is None or subprocess.run(
            [*git, 'diff', '--cached', '--quiet'], env=shared_env).returncode == 0
        base = run('rev-parse', '--verify', 'HEAD', capture_output=True, text=True, check=False)
        if base.returncode == 0:run('read-tree', base.stdout.strip())
        else:run('read-tree', '--empty')
        if only is not None:
            paths = sorted(set(only))
            if not paths:
                raise ValueError('explicit snapshot requires regular relative files')
            identities = {}
            for p in paths:
                data, identities[p] = read_source(root, p)
                reason = secret_reason(data)
                if reason:
                    raise ValueError('credential scan refused: ' + p + ' (' + reason + ')')
            run('add', '-f', '--', *paths)
            verify_sources(identities)
            # Scan the exact indexed bytes, as the full snapshot path does.
            # A path-based commit would re-stage the mutable worktree after the
            # scan and could introduce bytes that were never checked.
            for p in paths:
                reason = secret_reason(run('show', ':' + p, capture_output=True).stdout)
                if reason:
                    raise ValueError('staged credential scan refused: ' + p + ' (' + reason + ')')
            run('commit', '-q', '--author=Codex Sol <codex@local>', '-m', message)
            publish_clean_index()
            head = run('rev-parse', 'HEAD', capture_output=True, text=True).stdout.strip()
            print(head)
            return head
        policy = json.loads((gd / 'tooling-policy.json').read_text())
        record = 'localci/tooling-exclusions.json' if root.name == 'codex-tasks' else 'sup/tooling-exclusions.json'
        extra_sources = (['devtools/library-docs-sources.json'] if root.name == 'codex-tasks' else
                         ['hooks/*', 'sup/git-bin/git', 'sup/enforcement-fix1b.md', 'LESSONS.md', 'SUPERVISOR.md', 'SUPERVISOR_CHECK.md', 'size-exempt-branches.txt'])
        allowed = [*policy['allow'], *extra_sources]
        sources, exclusions, boundaries = [], [], []
        identities = {}
        # Filename keywords are not secrets. Keep only structural/runtime denies.
        deny = [g for g in policy['deny'] if g not in ('*credential*', '*secret*', '*token*')]
        for directory in policy['directories']:
            for parent, dirs, files in os.walk(root / directory, followlinks=False):
                for d in list(dirs):
                    p = Path(parent) / d
                    if d in policy['prune'] or p.is_symlink():
                        boundaries.append(dict(path=p.relative_to(root).as_posix() + '/',
                            reason='runtime/non-tooling tree' if d in policy['prune'] else 'symlink: target outside inventory'))
                        dirs.remove(d)
                for name in files:
                    p = Path(parent) / name
                    rel = p.relative_to(root).as_posix()
                    info = p.lstat()
                    if not stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                        raise ValueError('inventory source must be a regular file: ' + rel)
                    # A path-qualified *.log source admission is an explicit
                    # exception to the generic runtime-log rule. Broad source
                    # trees (fixtures/**, rules/**) do not waive any runtime
                    # deny; backups, env files, symlinks and credentials retain
                    # their independent refusals.
                    admitted_log = any('/' in g and not g.startswith(('*', '?', '[')) and
                                       g.endswith('.log') and fnmatch.fnmatch(rel, g) for g in allowed)
                    reason = ('symlink: target outside inventory' if stat.S_ISLNK(info.st_mode) else
                              next(('runtime/backup or sensitive file rule: ' + g for g in deny
                                    if fnmatch.fnmatch(rel, g) and not (g == '*.log' and admitted_log)), None))
                    if reason is None and not any(fnmatch.fnmatch(rel, g) for g in allowed) and rel != record:
                        reason = 'outside declared source inventory'
                    if reason:
                        exclusions.append(dict(path=rel, reason=reason))
                    else:
                        sources.append(rel)
                        identities[rel] = info
        if root.name == 'codex-tasks':
            sources += [p for p in ('owner-answers.chain.tsv', 'sol-libadmit.md') if (root / p).is_file()]
        tracked = set(filter(None, run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')))
        clean = set(sources) | {record}
        dropped = [s for s in tracked - clean if (root / s).exists()]
        if dropped:
            raise ValueError('refusing to untrack existing source: ' + ', '.join(sorted(dropped)))
        for rel in sorted(clean - {record}):
            blob, identities[rel] = read_source(root, rel, identities.get(rel))
            reason = secret_reason(blob)
            if reason:
                raise ValueError('credential scan refused entire commit: ' + rel + ' (' + reason + ')')
        data = dict(version=1, scope=policy['directories'], allow=allowed,
                    excluded_files=sorted(exclusions, key=lambda x:x['path']),
                    excluded_trees=sorted(boundaries, key=lambda x:x['path']),
                    scanner='credential formats; no installed secret-scanner library; never exclude on content')
        target = root / record
        # All live content writes use the pilot's atomic editor, including this record.
        with tempfile.TemporaryDirectory(prefix='sol-index-') as tmp:
            old, new = Path(tmp)/'old', Path(tmp)/'new'
            new.write_text(json.dumps(data, indent=2) + '\n')
            safe = Path(__file__).resolve().with_name('safe-edit.py')
            if target.exists():
                old.write_bytes(read_source(root, record, identities.get(record))[0])
                command = [str(safe), str(target), str(old), str(new)]
            else:
                command = [str(safe), '--create', str(target), str(new)]
            if not target.exists() or read_source(root, record)[0] != new.read_bytes():
                subprocess.run([sys.executable, *command], check=True, stdout=subprocess.DEVNULL)
        _, identities[record] = read_source(root, record)
        # Force only scanned inventory entries; stale ignores must never hide source.
        run('add', '-f', '--', *sorted(clean))
        missing = sorted(s for s in tracked if not (root / s).exists())
        if missing:
            run('add', '-u', '--', *missing)
        verify_sources(identities)
        staged = list(filter(None, run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')))
        for rel in staged:
            if secret_reason(run('show', ':' + rel, capture_output=True).stdout):
                raise ValueError('staged credential scan refused: ' + rel)
        run('commit', '--allow-empty', '-q', '--author=Codex Sol <codex@local>', '-m', message)
        publish_clean_index()
        head = run('rev-parse', 'HEAD', capture_output=True, text=True).stdout.strip()
        print(head)
        print(f'scanned/tracked {len(staged)} sources; explicit exclusions {len(exclusions)}', file=sys.stderr)
        return head


def main():
    args = sys.argv[1:]
    ci = bool(args and args[0] == '--ci')
    if ci:
        args.pop(0)
    only = args[2:] if len(args) > 2 and args[1] == '--only' else None
    if (len(args) != 1 and only is None) or not args[0].strip():
        raise SystemExit('usage: tooling-commit.sh [--ci] "message"')
    base = Path('/home/khalid/work')
    snapshot(base / ('codex-tasks' if ci else 'baloot-autopilot3'),
             base / ('ci-tooling.git' if ci else 'ap3-tooling.git'), args[0], only=only)


if __name__ == '__main__':
    main()
