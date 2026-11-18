#!/usr/bin/env python3
"""600 physical lines for all shipped text, with a new 256-KiB byte cap.

Exact immutable evidence exceptions derive from the explicit trusted PR base;
legacy Python/shell debt can only shrink. Candidate bytes include untracked
physical members. Sealed vendor and generated worker exemptions require proof.
"""
import argparse
import hashlib
import json
from pathlib import Path
import stat
import subprocess

if __package__:
    from .size_inventory import shipped_names,vendor_seal,check_tools,pilot_runtime_member
    from .text_size_policy import TEXT_DEBT,BYTE_LIMIT,policy,validate_text_debt,text_bounds,text_member
else:
    from size_inventory import shipped_names,vendor_seal,check_tools,pilot_runtime_member
    from text_size_policy import TEXT_DEBT,BYTE_LIMIT,policy,validate_text_debt,text_bounds,text_member

TEXT_MIGRATION_ANCHOR = 'be9b43f0422a91312f352fe3c6d7ec36f4bd74c7'
ANCHOR = '0c06debbdf31e8d3bd2101eaeb433303917978d8'
BOOTSTRAP_BASE = '45b782d09210287ecf4bf3f89557f3ad2ece682e'
LANDING_TRANSITION_BASE = '42563356326b50907dee6d05d4112430666d5923'
MIGRATION_BASES = (LANDING_TRANSITION_BASE,)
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
        if name.startswith('companion/') or pilot_runtime_member(name) or kind != 'blob':
            continue
        raw = git(root, 'cat-file', 'blob', sha)
        records[name] = dict(blob=sha, count=count(raw), mode=mode, bytes=len(raw),
                             sha256=hashlib.sha256(raw).hexdigest(),text=text_member(name,raw))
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


def check(root, base, migration=False, git_root=None, *, tools_root=None):
    root=Path(root)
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
    text_policy=policy(candidate_bytes(root,TEXT_DEBT))
    old_text=git(repository,'show',base+':'+TEXT_DEBT) if TEXT_DEBT in prior else None
    initial=text_policy['exceptions'] and (old_text is None or isinstance(json.loads(old_text),list))
    migration_inventory=base_inventory(repository,TEXT_MIGRATION_ANCHOR) if initial else None
    if migration and base == LANDING_TRANSITION_BASE:
        migration_inventory=base_inventory(repository,TEXT_MIGRATION_ANCHOR)
    text_validation_prior=dict(prior)
    if migration and base == LANDING_TRANSITION_BASE:
        text_validation_prior.update(migration_inventory)
    text_exceptions=validate_text_debt(text_policy,text_validation_prior,old_text,migration_inventory=migration_inventory)
    text_prior=dict(prior)
    if migration and base == LANDING_TRANSITION_BASE:
        for row in text_policy['exceptions']:
            historical=migration_inventory.get(row['path'])
            if historical is None:
                raise ValueError('text debt not frozen against trusted base: '+row['path'])
            text_prior[row['path']]=historical
    errors, report = [], []
    tracked=[n.decode('utf-8','surrogateescape') for n in git(repository,'ls-files','-z').split(b'\0') if n]
    try:names=shipped_names(root,tracked)
    except (OSError,ValueError) as error:
        return ['candidate inventory: '+str(error)],report
    sealed=None;vendor_failed=False
    try:sealed=vendor_seal(root,repository,base,git,candidate_bytes,
                           manifest_origin='c58ef4f0e47e44b8aa11c710df8706de70923bfb'
                           if migration and base == LANDING_TRANSITION_BASE else None)
    except (OSError,ValueError,subprocess.CalledProcessError) as error:
        errors.append('companion: '+str(error));vendor_failed=True
    for name in names:
        if name.startswith('companion/'):
            if not vendor_failed and (sealed is None or name!='companion/manifest.json' and name[10:] not in sealed):
                errors.append(name+': unsealed vendor member')
            continue
        enforced=Path(name).suffix in ('.py','.sh')
        try:
            raw=candidate_bytes(root,name)
            if raw is None:continue
            if text_member(name,raw):
                if b'\0' in raw:
                    errors.append(name+(': binary source' if enforced else ': NUL byte in declared text'))
                else:raw.decode('utf-8')
            n=count(raw)
            errors.extend(text_bounds(name,raw,text_prior,text_exceptions,count))
            if not enforced:
                if (text_member(name,raw) and n>600) or len(raw)>BYTE_LIMIT:
                    report.append(dict(path=name,count=n,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
                continue
            if n<=600:
                if name in allowed:errors.append(name+': remove retired debt')
                continue
            ceiling=min(allowed.get(name,{}).get('count',600),prior.get(name,{}).get('count',600))
            if n>ceiling:errors.append(f'{name}: {n} > {ceiling}')
        except (OSError,ValueError) as error:errors.append(name+': '+str(error))
    if tools_root is not None:
        try:
            generated=check_tools(root,Path(tools_root),repository,base,git,candidate_bytes,sealed,count,BYTE_LIMIT)
            if generated:report.append(dict(generated,path='@tools/'+generated['path'],generated=True))
        except (OSError,ValueError,subprocess.CalledProcessError) as error:
            errors.append('shipped tools: '+str(error))
    return errors, report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--base', help='trusted parent commit supplied by the supervisor')
    parser.add_argument('--migration', action='store_true', help='explicit recorded pre-policy migration only')
    parser.add_argument('--git-root', type=Path, help='source Git checkout for a frozen candidate')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--tools-root', type=Path, help='assembled companion output to verify')
    args = parser.parse_args()
    try:
        errors, report = check(args.root, args.base,
                               args.migration, args.git_root, tools_root=args.tools_root)
        if args.report:
            args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(f'size guard: {len(errors)} errors; retained oversized artifacts: {len(report)}')
        for error in errors:
            print(error)
        raise SystemExit(bool(errors))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, str(error) + '\n')
