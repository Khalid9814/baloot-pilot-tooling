#!/usr/bin/env python3
"""Commit all declared tooling sources; credentials refuse the whole snapshot.

No installed secret-scanner library (2026-11-11: importlib.metadata inventory).
Use credential-format regexes, never prose keywords. Exclusions are committed as
explicit path/reason records; an already tracked file can never silently disappear.
"""
import fcntl
import fnmatch
import json
import os
from pathlib import Path
import re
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


def snapshot(root, gd, message, only=None):
    git = ['git', '--git-dir=' + str(gd), '--work-tree=' + str(root)]
    def run(*a, **kw):
        return subprocess.run([*git, *a], check=True, **kw)
    with (gd / 'tooling.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if only is not None:
            paths = sorted(set(only))
            if not paths or any(Path(p).is_absolute() or '..' in Path(p).parts or
                                (root / p).is_symlink() or not (root / p).is_file() for p in paths):
                raise ValueError('explicit snapshot requires regular relative files')
            for p in paths:
                reason = secret_reason((root / p).read_bytes())
                if reason:
                    raise ValueError('credential scan refused: ' + p + ' (' + reason + ')')
            # Refuse an existing index delta; never absorb another author's stage.
            if subprocess.run([*git, 'diff', '--cached', '--quiet']).returncode:
                raise ValueError('index already staged; refusing to sweep other work')
            run('add', '-f', '--', *paths)
            # Scan the exact indexed bytes, as the full snapshot path does.
            # A path-based commit would re-stage the mutable worktree after the
            # scan and could introduce bytes that were never checked.
            for p in paths:
                reason = secret_reason(run('show', ':' + p, capture_output=True).stdout)
                if reason:
                    raise ValueError('staged credential scan refused: ' + p + ' (' + reason + ')')
            run('commit', '-q', '--author=Codex Sol <codex@local>', '-m', message)
            head = run('rev-parse', 'HEAD', capture_output=True, text=True).stdout.strip()
            print(head)
            return head
        policy = json.loads((gd / 'tooling-policy.json').read_text())
        record = 'localci/tooling-exclusions.json' if root.name == 'codex-tasks' else 'sup/tooling-exclusions.json'
        extra_sources = (['devtools/library-docs-sources.json'] if root.name == 'codex-tasks' else
                         ['hooks/*', 'sup/git-bin/git', 'sup/enforcement-fix1b.md', 'LESSONS.md', 'SUPERVISOR.md', 'SUPERVISOR_CHECK.md', 'size-exempt-branches.txt'])
        allowed = [*policy['allow'], *extra_sources]
        sources, exclusions, boundaries = [], [], []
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
                    # A path-qualified *.log source admission is an explicit
                    # exception to the generic runtime-log rule. Broad source
                    # trees (fixtures/**, rules/**) do not waive any runtime
                    # deny; backups, env files, symlinks and credentials retain
                    # their independent refusals.
                    admitted_log = any('/' in g and not g.startswith(('*', '?', '[')) and
                                       g.endswith('.log') and fnmatch.fnmatch(rel, g) for g in allowed)
                    reason = ('symlink: target outside inventory' if p.is_symlink() else
                              next(('runtime/backup or sensitive file rule: ' + g for g in deny
                                    if fnmatch.fnmatch(rel, g) and not (g == '*.log' and admitted_log)), None))
                    if reason is None and not any(fnmatch.fnmatch(rel, g) for g in allowed) and rel != record:
                        reason = 'outside declared source inventory'
                    if reason:
                        exclusions.append(dict(path=rel, reason=reason))
                    else:
                        sources.append(rel)
        if root.name == 'codex-tasks':
            sources += [p for p in ('owner-answers.chain.tsv', 'sol-libadmit.md') if (root / p).is_file()]
        tracked = set(filter(None, run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')))
        clean = set(sources) | {record}
        dropped = [s for s in tracked - clean if (root / s).exists()]
        if dropped:
            raise ValueError('refusing to untrack existing source: ' + ', '.join(sorted(dropped)))
        for rel in sorted(clean - {record}):
            reason = secret_reason((root / rel).read_bytes())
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
                old.write_text(target.read_text())
                command = [str(safe), str(target), str(old), str(new)]
            else:
                command = [str(safe), '--create', str(target), str(new)]
            if not target.exists() or target.read_text() != new.read_text():
                subprocess.run([sys.executable, *command], check=True, stdout=subprocess.DEVNULL)
        # Force only scanned inventory entries; stale ignores must never hide source.
        run('add', '-f', '--', *sorted(clean))
        missing = sorted(s for s in tracked if not (root / s).exists())
        if missing:
            run('add', '-u', '--', *missing)
        staged = list(filter(None, run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')))
        for rel in staged:
            if secret_reason(run('show', ':' + rel, capture_output=True).stdout):
                raise ValueError('staged credential scan refused: ' + rel)
        run('commit', '--allow-empty', '-q', '--author=Codex Sol <codex@local>', '-m', message)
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
