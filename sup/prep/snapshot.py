"""Pin the explicit prep shell closure before any source/state/network action.

Loaded from digest-checked bytes by prep.sh. No directory glob or live fallback.
Existing external shell sources are relocated only in the private snapshot.
"""
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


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
    paths = {'prep.sh': entry.read_bytes(),
             'sup/prep/closure.json': manifest_raw}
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
    if entry.read_bytes() != paths['prep.sh']:
        raise ValueError('entry changed while pinning')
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
    try:
        print(pin(sys.argv[1], manifest_raw, sys.argv[2]))
    except Exception as error:
        print('prep snapshot refused: ' + str(error), file=sys.stderr)
        sys.exit(1)
