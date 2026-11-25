"""Typed central reader for the claim refresh transport."""
import base64
import hashlib
import json
from pathlib import Path
import re
import stat
import sys

MAX_FILE = 32 * 1024 * 1024
MAX_RECORDS = 256


def member_names(root, pr):
    """Return the single explicit claim-refresh allowlist plus matching dynamic names."""
    root = Path(root)
    names = {f'evidence-{pr}.md', f'evidence-{pr}.md.identity.json',
             f'pending-squash-{pr}.json', f'pending-squash-{pr}.bundle',
             f'guidance-{pr}.md', f'repair-notes-{pr}.md',
             f'owner-continue-{pr}', f'fixcount-{pr}',
             f'pr-lifecycle-{pr}.json', f'counter-projections/{pr}.json',
             f'github-ci-only-{pr}', 'fix-round-limit', f'ESCALATE-{pr}',
             f'owner-scope-{pr}'}
    evidence = root / 'evidence' / str(pr)
    names.add(f'evidence/{pr}/index.json')
    if evidence.exists():
        for member in evidence.glob('*/*/*'):
            if member.is_file() and member.name in ('transcript.md', 'identity.json'):
                names.add(member.relative_to(root).as_posix())
    names.update(path.name for path in root.glob(f'guidance-used-{pr}-*.md'))
    grants = root / 'owner-grants'
    if grants.exists():
        if grants.is_symlink() or not grants.is_dir():
            raise ValueError('invalid central authority directory')
        names.update('owner-grants/' + path.name for path in grants.iterdir()
                     if re.fullmatch(r'(?:continue|scope)-' + pr + r'-[0-9a-f]{64}\.json', path.name))
    return sorted(names)

def _scan(root, pr):
    from repair_lifecycle.records import read
    import decision_inventory
    rows = {}
    view = decision_inventory.read_view(root, locked=True)
    names = member_names(root, pr)
    if len(names) > MAX_RECORDS:
        raise ValueError('claim snapshot exceeds MAX_SNAPSHOT_RECORDS')
    for name in names:
        if name in ('fix-round-limit', f'owner-continue-{pr}', f'github-ci-only-{pr}'):
            raw = view.decisions.get(name)
            rows[name] = None if raw is None else dict(
                data=base64.b64encode(raw).decode(),
                sha256=hashlib.sha256(raw).hexdigest(), mtime_ns=0)
            continue
        path = root / name
        if path.is_symlink():
            raise ValueError('symlink state')
        try:
            before = path.lstat()
        except FileNotFoundError:
            rows[name] = None
            continue
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_FILE:
            raise ValueError('invalid central state member')
        raw = read(path, MAX_FILE)
        after = path.lstat()
        if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError('state moved during read')
        rows[name] = dict(data=base64.b64encode(raw).decode(),
                          sha256=hashlib.sha256(raw).hexdigest(), mtime_ns=after.st_mtime_ns)
    evidence = rows.get(f'evidence-{pr}.md')
    if evidence is None or not evidence['data']:
        raise ValueError('required authoritative evidence missing')
    sys.path.insert(0, str(root.parent / 'sup'))
    from repair_projection import claim_source
    return claim_source(root, pr, rows)


def snapshot(root, pr):
    root = Path(root)
    if not re.fullmatch(r'[1-9][0-9]*', str(pr)):
        raise ValueError('invalid PR')
    sys.path.insert(0, str(root.parent / 'sup'))
    from pr_lifecycle import claim_mutex
    with claim_mutex(root):
        second = _scan(root, str(pr))
    payload = json.dumps(second, sort_keys=True).encode()
    return dict(pr=str(pr), sha256=hashlib.sha256(payload).hexdigest(), records=second)


def dispatch(args):
    """Preserve the former central CLI's output and refusal status."""
    from pr_lifecycle import InstallRecoveryRefused
    try:
        print(json.dumps(snapshot(args[0], args[1]), sort_keys=True))
    except (OSError, ValueError, KeyError, TypeError, InstallRecoveryRefused) as error:
        print(f'authoritative state unavailable: {error}', file=sys.stderr)
        return 1
    return 0
