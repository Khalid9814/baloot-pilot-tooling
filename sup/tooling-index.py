#!/usr/bin/env python3
"""Stage the declared source inventory, scan it, and make a local tooling commit."""
import fcntl
import fnmatch
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone


def main():
    args = sys.argv[1:]
    ci = bool(args and args[0] == '--ci')
    if ci:
        args.pop(0)
    if len(args) != 1 or not args[0].strip():
        raise SystemExit('usage: tooling-commit.sh [--ci] "message"')
    base = Path('/home/khalid/work')
    gd = base / ('ci-tooling.git' if ci else 'ap3-tooling.git')
    root = base / ('codex-tasks' if ci else 'baloot-autopilot3')
    git = ['git', '--git-dir=' + str(gd), '--work-tree=' + str(root)]
    def run(*a, **kw):
        return subprocess.run([*git, *a], check=True, **kw)
    with (gd / 'tooling.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        policy = json.loads((gd / 'tooling-policy.json').read_text())
        pattern = run('config', '--get', 'tooling.scanPattern', capture_output=True, text=True).stdout.strip()
        if not pattern:
            raise SystemExit('missing scan policy')
        paths = []
        for directory in policy['directories']:
            for parent, dirs, files in os.walk(root / directory, followlinks=False):
                dirs[:] = [d for d in dirs if d not in policy['prune'] and not (Path(parent) / d).is_symlink()]
                for name in files:
                    p = Path(parent) / name
                    rel = p.relative_to(root).as_posix()
                    if p.is_symlink() or any(fnmatch.fnmatch(rel, g) for g in policy['deny']):
                        continue
                    if any(fnmatch.fnmatch(rel, g) for g in policy['allow']):
                        paths.append(rel)
        paths = sorted(set(paths))
        excluded, clean = [], []
        for rel in paths:
            r = subprocess.run(['grep', '-iIlE', pattern, '--', str(root / rel)], stdout=subprocess.DEVNULL)
            if r.returncode == 0:
                excluded.append(rel)
            elif r.returncode == 1:
                clean.append(rel)
            else:
                raise SystemExit('source scan failed: ' + rel)
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        backup = Path('/tmp/sol-bak-' + stamp)
        for p in (gd / 'info/exclude', gd / 'scan-excluded.json'):
            dest = backup / p.relative_to('/')
            dest.parent.mkdir(parents=True, exist_ok=True)
            if p.exists():
                shutil.copy2(p, dest)
            else:
                dest.with_name(dest.name + '.absent').touch()
        for p, data in ((gd / 'info/exclude', policy['exclude'] + ''.join('/' + s + '\n' for s in excluded)),
                        (gd / 'scan-excluded.json', json.dumps(excluded, indent=2) + '\n')):
            tmp = p.with_name(p.name + '.tmp-sol')
            tmp.write_text(data)
            os.replace(tmp, p)
        tracked = run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')
        remove = [s for s in tracked if s and s not in clean]
        if remove:
            run('rm', '--cached', '-q', '--', *remove)
        # git's ignore policy is applied in addition to the declared inventory.
        clean = [s for s in clean if subprocess.run([*git, 'check-ignore', '-q', '--no-index', '--', s]).returncode == 1]
        if clean:
            run('add', '--', *clean)
        staged = run('ls-files', '-z', capture_output=True).stdout.decode().split('\0')
        for rel in filter(None, staged):
            blob = run('show', ':' + rel, capture_output=True).stdout
            r = subprocess.run(['grep', '-iIlE', pattern], input=blob, stdout=subprocess.DEVNULL)
            if r.returncode != 1:
                raise SystemExit('staged source scan refused: ' + rel)
        run('commit', '--allow-empty', '-q', '--author=Codex Sol <codex@local>', '-m', args[0])
        print(run('rev-parse', 'HEAD', capture_output=True, text=True).stdout.strip())
        print(f'scanned {len(paths)} sources; excluded {len(excluded)}; tracked {len(list(filter(None, staged)))}', file=sys.stderr)


if __name__ == '__main__':
    main()
