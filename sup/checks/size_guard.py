#!/usr/bin/env python3
"""600 physical lines; trusted Git-base debt can only shrink. Offline.

Canonical command: python3 -B sup/checks/size_guard.py --base <trusted-parent>
The recorded pre-policy bases are accepted only with --migration. Callers supply the
trusted PR parent, never the candidate head. Other text (including scripts with
other suffixes or no suffix) >600 is reported, not enforced until S12.
"""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import subprocess

ANCHOR = '0c06debbdf31e8d3bd2101eaeb433303917978d8'
BOOTSTRAP_BASE = '45b782d09210287ecf4bf3f89557f3ad2ece682e'
MIGRATION_BASES = (ANCHOR, BOOTSTRAP_BASE)
DEBT = 'sup/checks/size-debt.json'


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args])


def count(raw):
    return raw.count(b'\n') + bool(raw and not raw.endswith(b'\n'))


def candidate_bytes(root, name):
    """Only ENOENT from lstat means a tracked path is not shipped.

    Git may inventory runtime artifacts omitted from a frozen generation. An
    absent candidate cannot ship oversized bytes. Inspect every present parent
    so a dangling symlink cannot masquerade as absence; all other lookup/read
    failures propagate, including ENOENT if a file disappears after inspection.
    """
    path = root
    parts = Path(name).parts
    for index, part in enumerate(parts):
        path = path / part
        try:
            mode = path.lstat().st_mode
        except FileNotFoundError:
            return None
        if index < len(parts) - 1:
            if not stat.S_ISDIR(mode):
                raise ValueError('non-directory or symlink parent')
        elif not stat.S_ISREG(mode):
            raise ValueError('non-regular source')
    if not mode & 0o444:
        raise ValueError('unreadable file')
    return path.read_bytes()


def base_inventory(root, base):
    records = {}
    for row in git(root, 'ls-tree', '-rz', base).split(b'\0'):
        if not row:
            continue
        meta, name = row.split(b'\t', 1)
        mode, kind, sha = meta.decode().split()
        name = name.decode('utf-8', 'surrogateescape')
        if name.startswith('companion/') or kind != 'blob':
            continue
        raw = git(root, 'cat-file', 'blob', sha)
        records[name] = dict(blob=sha, count=count(raw), mode=mode,
                             text=b'\0' not in raw)
    return records


def validate_debt(debt, anchor, trusted=None):
    if len({row['path'] for row in debt}) != len(debt):
        raise ValueError('duplicate debt path')
    permitted = {r['path']: r for r in trusted} if trusted is not None else None
    for row in debt:
        old = anchor.get(row['path'])
        if (Path(row['path']).suffix not in ('.py', '.sh') or not old
                or old['count'] <= 600 or row['base_blob'] != old['blob']
                or row['count'] != old['count']):
            raise ValueError('debt not frozen against anchor: ' + row['path'])
        if permitted is not None and permitted.get(row['path']) != row:
            raise ValueError('candidate cannot add/alter debt: ' + row['path'])


def check(root, base, migration=False, git_root=None):
    if not base or (base in MIGRATION_BASES and not migration):
        raise ValueError('explicit trusted parent required; pre-policy base requires --migration')
    if migration and base not in MIGRATION_BASES:
        raise ValueError('--migration is restricted to the recorded pre-policy bases')
    repository = git_root or root
    anchor = base_inventory(repository, ANCHOR)
    prior = anchor if base == ANCHOR else base_inventory(repository, base)
    debt = json.loads((root / DEBT).read_bytes())
    old_debt = None
    if DEBT in prior:
        if migration:
            raise ValueError('--migration refuses a base that already has a size debt policy')
        old_debt = json.loads(git(repository, 'show', base + ':' + DEBT))
    elif not migration:
        raise ValueError('trusted base lacks size debt policy')
    validate_debt(debt, anchor, old_debt)
    allowed = {r['path']: r for r in debt}
    errors, report = [], []
    # A frozen qualification artifact has no .git. The supervisor can supply
    # its source checkout explicitly; candidate bytes are always read at root.
    tracked = git(repository, 'ls-files', '-z').split(b'\0')
    for raw_name in tracked:
        if not raw_name:
            continue
        name = raw_name.decode('utf-8', 'surrogateescape')
        if name.startswith('companion/'):
            continue
        path = root / name
        enforced = path.suffix in ('.py', '.sh')
        try:
            raw = candidate_bytes(root, name)
            if raw is None:
                continue
            if b'\0' in raw:
                if enforced:
                    errors.append(name + ': binary source')
                continue
            if enforced:
                raw.decode('utf-8')  # Malformed first-party source fails closed.
            n = count(raw)
            if not enforced:
                if n > 600:
                    report.append(dict(path=name, count=n,
                                       sha256=hashlib.sha256(raw).hexdigest()))
                continue
            if n <= 600:
                if name in allowed:
                    errors.append(name + ': remove retired debt')
                continue
            ceiling = min(allowed.get(name, {}).get('count', 600),
                          prior.get(name, {}).get('count', 600))
            if n > ceiling:
                errors.append(f'{name}: {n} > {ceiling}')
        except (OSError, ValueError) as error:
            errors.append(name + ': ' + str(error))
    return errors, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--base', help='trusted parent commit supplied by the supervisor')
    parser.add_argument('--migration', action='store_true', help='explicit recorded pre-policy migration only')
    parser.add_argument('--git-root', type=Path, help='source Git checkout for a frozen candidate')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    try:
        errors, report = check(args.root, args.base,
                               args.migration, args.git_root)
        if args.report:
            args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(f'size guard: {len(errors)} errors; other oversized text: {len(report)}')
        for error in errors:
            print(error)
        raise SystemExit(bool(errors))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error) + '\n')
