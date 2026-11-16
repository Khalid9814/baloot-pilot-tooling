#!/usr/bin/env python3
"""Rerunnable S1 byte certificate and Bash function comparison (offline)."""
import difflib
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .prep_certificate import certificate, digest, historical_bytes, revisions, verify_wiring
else:
    from prep_certificate import certificate, digest, historical_bytes, revisions, verify_wiring

ROOT = Path(__file__).resolve().parents[2]


def original_modules(root=ROOT):
    manifest = certificate(root)
    wiring = {r['path']: r['replacements'] for r in manifest['wiring']}
    for row in manifest['ranges']:
        data = (root / row['path']).read_bytes()
        changes = {r['path']: r for r in manifest.get('behavior_revisions', [])}
        if row['path'] in changes:
            change = changes[row['path']]
            if hashlib.sha256(data).hexdigest() != change['current_sha256']:
                raise ValueError('unaudited behavior revision: ' + row['path'])
            data = historical_bytes(root, change['historical_path'])
            if hashlib.sha256(data).hexdigest() != change['historical_sha256']:
                raise ValueError('historical behavior bytes changed: ' + row['path'])
        if row['path'] != 'prep.sh' and (row['module_start'] != 0 or len(data) != row['module_end']):
            raise ValueError('unaccounted module bytes: ' + row['path'])
        raw = data[row['module_start']:row['module_end']]
        for old, new in reversed(wiring.get(row['path'], [])):
            if new.encode() not in raw:
                raise ValueError('wiring missing: ' + row['path'])
            raw = raw.replace(new.encode(), old.encode())
        yield row, raw


def reconstruct(root=ROOT):
    manifest = certificate(root)
    chunks = [(r['start'], r['end'], bytes.fromhex(r['hex']))
              for r in manifest['entry_parent_ranges']]
    for row, raw in original_modules(root):
        chunks.append((row['parent_start'], row['parent_end'], raw))
    cursor = 0
    output = bytearray()
    for start, end, raw in sorted(chunks):
        if start != cursor or end - start != len(raw):
            raise ValueError('non-bijective byte map at ' + str(cursor))
        output.extend(raw)
        cursor = end
    return bytes(output)


def declarations(raw):
    # These names/spans are an audited inventory, not a Bash grammar parser.
    # Bash validates every selected complete definition and normalizes declare -f.
    names = re.findall(rb'^([a-zA-Z_][a-zA-Z_0-9]*)\(\) \{', raw, re.M)
    fragments = []
    for name in names:
        start = raw.index(name + b'() {')
        newline = raw.index(b'\n', start)
        if raw[newline - 1:newline] == b'}':
            end = newline
        else:
            end = raw.index(b'\n}', start) + 2
        fragments.append(raw[start:end])
    script = b'\n'.join(fragments) + b'\ndeclare -f ' + b' '.join(names) + b'\n'
    result = subprocess.run(['bash', '--noprofile', '--norc'], input=script,
                            capture_output=True, check=True)
    return names, result.stdout


def wiring_diff(root=ROOT):
    manifest = certificate(root)
    parent = reconstruct(root)
    entry = (root / 'prep.sh').read_text()
    before = parent[:manifest['entry_parent_ranges'][0]['end']].decode()
    delta = ''.join(difflib.unified_diff(before.splitlines(True),
                                       entry.splitlines(True),
                                       fromfile='parent bootstrap (lines 1-26)',
                                       tofile='candidate entry + explicit stage sequence'))
    for row, original in original_modules(root):
        candidate = (root / row['path']).read_bytes()
        if row['path'] == 'prep.sh':candidate = candidate[row['module_start']:row['module_end']]
        delta += ''.join(difflib.unified_diff(
            original.decode().splitlines(True), candidate.decode().splitlines(True),
            fromfile='parent range -> ' + row['path'], tofile=row['path'], n=0))
    for path, edits in manifest['source_wiring'].items():
        original = (root / path).read_text()
        candidate = original
        for old, new in edits:
            candidate = candidate.replace(old, new)
        delta += ''.join(difflib.unified_diff(
            original.splitlines(True), candidate.splitlines(True),
            fromfile=path, tofile='private snapshot only: ' + path, n=0))
    for name in ('sup/prep/snapshot.py', 'sup/prep/snapshot.sh'):
        delta += ''.join(difflib.unified_diff(
            [], (root / name).read_text().splitlines(True),
            fromfile='/dev/null', tofile=name + ' (new bootstrap)', n=0))
    revision=revisions(root)
    if revision is not None:
        for item in revision.get('introduced_modules',[]):
            path=item['path'];raw=(root/path).read_bytes()
            if digest(raw)!=item['sha256']:raise ValueError('introduced prep module changed: '+path)
            delta += ''.join(difflib.unified_diff(
                [], raw.decode().splitlines(True), fromfile='/dev/null',
                tofile=path+' (explicit Task-effect module)', n=0))
    return delta


def verify(root=ROOT):
    # Share the exact sealed-closure read path with selftest and source tests.
    if __package__:
        from .prep_source import read_prep
    else:
        from prep_source import read_prep
    read_prep(root / 'prep.sh')
    manifest = certificate(root)
    if manifest.get('behavior_revisions'):
        historical = root / 'sup/prep/history/s1-extraction.json'
        if hashlib.sha256(historical.read_bytes()).hexdigest() != manifest['historical_certificate_sha256']:
            raise ValueError('historical extraction certificate changed')
        old = json.loads(historical.read_bytes())
        for key in ('ranges', 'wiring', 'entry_parent_ranges', 'parent_blob', 'parent_sha256'):
            if manifest[key] != old[key]:raise ValueError('historical extraction map changed')
    parent = reconstruct(root)
    blob_id = hashlib.sha1(b'blob ' + str(len(parent)).encode() + b'\0' + parent).hexdigest()
    if blob_id != manifest['parent_blob']:
        raise ValueError('parent Git blob identity mismatch')
    # Frozen landing artifacts intentionally have no .git. The recorded Git
    # object ID and SHA-256 still verify reconstruction there; in a checkout,
    # also compare against the independent parent object from the local DB.
    if (root / '.git').exists():
        git_parent = subprocess.check_output(['git', '-C', str(root), 'cat-file',
                                             'blob', manifest['parent_blob']])
        if parent != git_parent:
            raise ValueError('parent reconstruction mismatch')
    if hashlib.sha256(parent).hexdigest() != manifest['parent_sha256']:
        raise ValueError('parent digest mismatch')
    for field, path in [('entry_sha256', 'prep.sh'),
                        ('closure_sha256', 'sup/prep/closure.json')]:
        if hashlib.sha256((root / path).read_bytes()).hexdigest() != manifest[field]:
            raise ValueError('unaudited wiring delta: ' + path)
    # Compare actual candidate definitions after undoing ONLY audited relocations.
    moved = b''.join(raw for _, raw in original_modules(root))
    old_names, old_decls = declarations(parent)
    new_names, new_decls = declarations(moved)
    if old_names != new_names or old_decls != new_decls:
        raise ValueError('declare -f mismatch')
    introduced=revisions(root) or {}
    added_names=[]
    for item in introduced.get('introduced_modules',[]):
        names,_=declarations((root/item['path']).read_bytes())
        if set(names)&(set(old_names)|set(added_names)):
            raise ValueError('introduced prep module shadows an extracted function')
        added_names.extend(names)
    shell_files = [root / 'prep.sh', *sorted((root / 'sup/prep').rglob('*.sh'))]
    for path in shell_files:
        subprocess.run(['bash', '-n', str(path)], check=True)
    subprocess.run(['bash', '-n'], input=parent, check=True)
    # Certificate carries the entire exact delta; changing any non-moved line
    # requires re-auditing its sealed entry/closure hashes and this diff artifact.
    delta = wiring_diff(root)
    verify_wiring(root, delta)
    return dict(parent_bytes=len(parent), mapped_modules=len(shell_files)-1,
                functions=len(old_names), recursive_bash_n='PASS',
                reconstruction='PASS', declare_f='HISTORICAL_PASS' if manifest.get('behavior_revisions') else 'PASS',
                behavior_revisions=len(manifest.get('behavior_revisions', [])),
                introduced_functions=len(added_names),wiring='PASS')


if __name__ == '__main__':
    print(json.dumps(verify(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else ROOT),
                     sort_keys=True))
