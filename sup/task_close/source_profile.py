"""Code-owned producer-byte binding; deployment permission remains independent.

Worker layout substitutions are reversed ONLY through the actual pinned v2
verifier's source/originals inventory. A checkout capture binds its actual code
bytes; it does not qualify a deployment or authorize a Task publisher.
"""
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess

SCHEMA = 'task-source-profile/v2'
_MAX_FILE = 32 * 1024 * 1024
_MAX_TOTAL = 128 * 1024 * 1024
_MAX_FILES = 4096
_FIXED = '''prep.sh baloot-autoreview-cloud.sh
sup/cloud_review/finding_targets.py
sup/task_custody.py sup/claim.sh sup/lease-publish.py
sup/pr_lifecycle.py sup/publication_fence.py sup/code_generation.py
sup/landing.py sup/landed_entry.py sup/run-landed.py
sup/prep/journal.py sup/prep/snapshot.py sup/tests/e2e/expected-failures.json'''.split()
_MINIMUM = {
    'sup/prep': '''adopt-existing author-selfcheck claims clone docs guidance
implement-task incidents initial-publication library-admission load-admission
mirror-escalation owner-grants packet-admission packet-reservation postgres
premerge-runtime primary-evidence publication publish-task recover-publication
repair-existing repair-exit repair-rounds review runtime select-task select-work
setup snapshot startup wake-supervisor workload-admission writer-admission
writer-verification'''.split(),
    'sup/cloud_review': '''candidates claims collect-results dispatch followups
publication'''.split(),
    'sup/task_close': '''__init__ accounting admission capability claims completion
custody engine identity locks notifications projections publishers records
source_profile source_profiles producer_binding run_custody canonical_run publication_drain publication_abort
local_projections local_projection_receipts worker_projections
worker_projection_working worker_transport worker_transport_recovery'''.split(),
    'sup/landing_parts': '''__init__ activation assembly bootstrap context custody
inventory qualification references'''.split(),
}


class Held(ValueError):
    """The installed producer source cannot prove the retained binding."""


def _encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _read(path, limit=_MAX_FILE):
    """No descendant symlinks/special files; retain an exact stable preimage."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size > limit:
        raise Held('source member is not a bounded regular file: ' + str(path))
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if _stamp(os.fstat(fd)) != _stamp(before):
            raise Held('source member changed before read')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            raw = stream.read(limit + 1)
        after = os.fstat(fd)
        if len(raw) > limit or _stamp(after) != _stamp(before):
            raise Held('source member changed during read')
    finally:
        os.close(fd)
    if _stamp(path.lstat()) != _stamp(before):
        raise Held('source member replaced during read')
    return raw, _stamp(before)


def _directory(path):
    st = path.lstat()
    if not stat.S_ISDIR(st.st_mode):
        raise Held('source directory must be physical: ' + str(path))
    return _stamp(st)


def _root():
    path = Path(os.path.abspath(__file__))
    if path.name != 'source_profile.py' or path.parent.name != 'task_close' or path.parent.parent.name != 'sup':
        raise Held('source profile is outside its code-owned module layout')
    for member in (path.parent, path.parent.parent):
        _directory(member)
    _read(path)
    pilot = path.parents[2]
    resolved = pilot.resolve(strict=True)
    # A live pilot alias may only normalize onto an actual qualified layout.
    if pilot != resolved and resolved.parent.parent.name not in ('generations', '.ap3-generations'):
        raise Held('unqualified source-root alias')
    if path.resolve(strict=True) != resolved / 'sup/task_close/source_profile.py':
        raise Held('source profile escaped its actual root')
    return resolved


def _members(pilot):
    directories = {'sup': _directory(pilot / 'sup')}
    names = set(_FIXED)
    for directory, minimum in _MINIMUM.items():
        target = pilot / directory
        directories[directory] = _directory(target)
        suffix = '.sh' if directory in ('sup/prep', 'sup/cloud_review') else '.py'
        required = {name + suffix for name in minimum}
        actual = {p.name for p in target.iterdir() if p.name.endswith(suffix)}
        if not required <= actual:
            raise Held('required producer modules missing: ' + directory)
        names.update(directory + '/' + name for name in actual)
    for name in names:
        for parent in Path(name).parents:
            if parent != Path('.'):
                directories[parent.as_posix()] = _directory(pilot / parent)
    if len(names) > _MAX_FILES:
        raise Held('producer inventory exceeds bound')
    return sorted(names), directories


def _module(name, pilot):
    module = importlib.import_module(name)
    expected = pilot / 'sup' / (name + '.py')
    _read(expected)
    if Path(module.__file__).resolve(strict=True) != expected:
        raise Held('source verifier imported from a foreign code root')
    return module


def _tooling_head(deployment):
    tooling = deployment.parent / 'ap3-tooling.git'
    if tooling.is_symlink() or not tooling.is_dir():
        raise Held('independent tooling repository missing')
    result = subprocess.run(
        ['/usr/bin/git', '--no-optional-locks', '--git-dir=' + str(tooling),
         'rev-parse', '--verify', 'refs/heads/tooling'],
        cwd='/', env={'PATH': '/usr/bin:/bin', 'HOME': '/nonexistent',
                      'GIT_CONFIG_NOSYSTEM': '1', 'GIT_CONFIG_GLOBAL': '/dev/null'},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True)
    head = result.stdout.decode('ascii').strip()
    if not re.fullmatch('[0-9a-f]{40}', head):
        raise Held('independent tooling ref is not a full commit')
    return head


def _mounted_receipt(deployment):
    """Verify the one fixed launcher bind; never discover roots from mounts."""
    anchor = deployment / '.task-source-receipt.json'
    raw, stamp = _read(anchor, 32 * 1024 * 1024)
    with open('/proc/self/mountinfo', 'rb') as stream:
        inventory = stream.read(1024 * 1024 + 1)
    if len(inventory) > 1024 * 1024:
        raise Held('mount inventory exceeds bound')
    matches = []
    for line in inventory.decode().splitlines():
        fields = line.split()
        if len(fields) < 10 or '-' not in fields:
            raise Held('invalid namespace mount inventory')
        target = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
        if target == str(anchor):
            matches.append(fields)
    device = str(os.major(stamp[0])) + ':' + str(os.minor(stamp[0]))
    if len(matches) != 1 or matches[0][2] != device or 'ro' not in matches[0][5].split(','):
        raise Held('source receipt lacks the exact fixed read-only launcher bind')
    record = json.loads(raw)
    generation = record.get('generation')
    if (not isinstance(generation, str) or not re.fullmatch('[0-9a-f]{64}', generation) or
            Path(matches[0][3]).name != generation + '.json' or
            Path(matches[0][3]).parent.name != 'receipts'):
        raise Held('source receipt bind is not the selected generation receipt')
    if _stamp(anchor.lstat()) != stamp:
        raise Held('source receipt bind changed during inspection')
    return record


def _current_receipt(pilot):
    deployment = pilot.parent.parent
    receipt = _mounted_receipt(deployment)
    verifier = _module('landing', pilot)
    manifest = receipt.get('manifest')
    if (receipt.get('schema') != verifier.SCHEMA or not isinstance(manifest, dict) or
            receipt.get('manifest_sha256') != verifier.digest(verifier.encoded(manifest)) or
            receipt.get('generation') != verifier.digest(verifier.encoded(dict(
                commit=receipt.get('commit'), manifest=receipt.get('manifest_sha256')))) or
            receipt.get('commit') != _tooling_head(deployment)):
        raise Held('source receipt differs from independently observed tooling generation')
    raw, _ = _read(pilot.parent / 'generation.json')
    if manifest.get('generation.json', {}).get('sha256') != _sha(raw):
        raise Held('fixed current generation differs from selected receipt')
    checks = receipt.get('checks', [])
    if (len(checks) != 2 or {row['name'] for row in checks} != {'selftest', 'e2e'} or
            any(row['rc'] != 0 for row in checks) or
            next(row for row in checks if row['name'] == 'e2e').get('report_sha256') !=
            verifier.digest(verifier.encoded(receipt['e2e']))):
        raise Held('source receipt lacks both actual qualification gates')
    policy_path = 'sup/tests/e2e/expected-failures.json'
    policy, _ = _read(pilot / policy_path)
    if manifest.get('baloot-autopilot3/' + policy_path, {}).get('sha256') != _sha(policy):
        raise Held('qualification policy differs from selected receipt')
    verifier.validate_report(receipt['e2e'], verifier.checked_policy(json.loads(policy)))
    return receipt


def _canonical(pilot):
    generation = pilot.parent
    if generation.parent.name == '.ap3-generations':
        host = generation.parents[2]
        verifier = _module('code_generation', pilot)
        selected = verifier.pinned(host)
        if selected != generation:
            raise Held('actual producer is not the current pinned worker generation')
        raw, _ = _read(generation / 'generation.json', 32 * 1024 * 1024)
        record = json.loads(raw)
        if record.get('version') != 2:
            raise Held('producer requires an independently bound v2 generation')
        return 'worker', record
    if generation.parent.name == 'generations':
        deployment = generation.parents[1]
        selected = _module('landing', pilot).verify_active(
            deployment, _tooling_head(deployment), check_aliases=False, allow_sync=True)
        if selected != generation:
            raise Held('actual producer differs from the active qualified generation')
        raw, _ = _read(deployment / 'receipts' / (generation.name + '.json'))
        return 'central', json.loads(raw)
    elif generation.name == 'current':
        return 'central', _current_receipt(pilot)
    return 'checkout', None


def _runtime(name, verifier):
    parts = Path(name).parts
    if parts[0] == 'baloot-autopilot3':
        return verifier.pilot_runtime_member(Path(*parts[1:]))
    if parts[0] == 'codex-tasks':
        relative = '/'.join(parts[1:])
        return any(relative == n or relative.startswith(n + '/')
                   for n in (*verifier.COMPANION_RUNTIME, *verifier.COMPANION_OUTPUT_DIRS))
    return True


def _inventory(pilot, verifier, checkout):
    """Complete shipped code, pruning existing runtime schema before reads."""
    files, modes, types, stamps, directories, total = {}, {}, {}, {}, {}, 0
    excluded = {'.git', 'node_modules', '__pycache__', '.agents', '.aws',
                '.codex', '.claude', '.config'} if checkout else set()
    roots = [('baloot-autopilot3', pilot), ('codex-tasks', pilot.parent / 'codex-tasks')]
    for prefix, root in roots:
        if prefix == 'codex-tasks' and not root.exists():
            continue
        _directory(root)
        def failed(error):
            raise error
        for parent, dirs, leaves in os.walk(root, followlinks=False, onerror=failed):
            parent = Path(parent)
            directories[parent] = _directory(parent)
            for leaf in sorted(dirs + leaves):
                path = parent / leaf
                name = prefix + '/' + path.relative_to(root).as_posix()
                if _runtime(name, verifier) or leaf in excluded:
                    if leaf in dirs:
                        dirs.remove(leaf)
                    continue
                if leaf in dirs:
                    _directory(path)
                    continue
                raw, stamps[path] = _read(path)
                total += len(raw)
                if total > _MAX_TOTAL or len(files) >= _MAX_FILES:
                    raise Held('complete source inventory exceeds bound')
                files[name], modes[name], types[name] = _sha(raw), stamps[path][2] & 0o7777 & ~0o222, 'file'
    return dict(files=files, modes=modes, types=types), stamps, directories


def capture():
    """Bind this producer's COMPLETE shipped code, never a requested subset."""
    try:
        pilot = _root()
        names, guards = _members(pilot)
        for name in names:
            _read(pilot / name)  # refuse symlinked verifier dependencies first
        verifier = _module('code_generation', pilot)
        kind, binding = _canonical(pilot)
        rows, stamps, directories = _inventory(pilot, verifier, kind == 'checkout')
        if kind == 'worker':
            if set(rows['files']) != set(binding['source']):
                raise Held('complete worker source inventory differs from verified index')
            # pinned() verified every original source hash and installed layout.
            rows['files'] = dict(binding['source'])
            if any(binding['types'].get(n, 'file') != 'file' for n in rows['files']):
                raise Held('symlinked source is unsupported')
        elif kind == 'central':
            expected = {n: r for n, r in binding['manifest'].items() if not _runtime(n, verifier)}
            if (set(expected) != set(rows['files']) or any(
                    r.get('sha256') != rows['files'][n] or
                    r.get('executable') != bool(rows['modes'][n] & 0o111)
                    for n, r in expected.items())):
                raise Held('complete mounted source differs from selected manifest')
            raw, _ = _read(pilot.parent / 'generation.json')
            index = json.loads(raw)
            identity = _sha(json.dumps(dict(version=2, commit=binding['commit'], **rows),
                                       sort_keys=True).encode())
            if index != dict(schema=1, commit=binding['commit'], generation=identity):
                raise Held('canonical source generation differs from actual complete code')
        if (_members(pilot) != (names, guards) or
                any(_stamp(path.lstat()) != stamp for path, stamp in stamps.items()) or
                any(_directory(path) != stamp for path, stamp in directories.items()) or
                _canonical(pilot) != (kind, binding)):
            raise Held('source generation changed during capture')
        body = dict(schema=SCHEMA, **rows)
        if len(_encoded(body)) > 2 * 1024 * 1024:
            raise Held('canonical source profile exceeds retained-row bound')
        return dict(body, digest=_sha(_encoded(body)))
    except Held:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError,
            ImportError, subprocess.SubprocessError) as error:
        raise Held('cannot attest producer source: ' + str(error)) from error


def require(row):
    """Match the canonical retained Task profile against the actual producer."""
    expected = row.get('source_profile') if isinstance(row, dict) else None
    keys = {'schema', 'files', 'modes', 'types', 'digest'}
    if not isinstance(expected, dict) or set(expected) != keys or expected['schema'] != SCHEMA:
        raise Held('Task complete-source profile missing or malformed')
    body = {key: expected[key] for key in keys - {'digest'}}
    if len(_encoded(body)) > 2 * 1024 * 1024 or expected['digest'] != _sha(_encoded(body)):
        raise Held('Task complete-source profile digest malformed')
    current = capture()
    if expected != current:
        raise Held('Task source profile differs from actual complete producer source')
    return current
