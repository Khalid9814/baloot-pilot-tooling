"""Unselected raw artifacts; no pointer, launcher, runtime mount or permission."""
import base64
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile

from .model import SCHEMA, digest, encoded, raw_layout, source_identity

MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024


class CaptureBudget:
    def __init__(self, remaining):self.remaining = remaining


def physical(path):
    path = Path(os.path.abspath(path))
    for member in (path, *path.parents):
        if member.is_symlink():raise ValueError('symlink raw artifact path')
    return path


def regular(path, budget=None):
    """Refuse nonregular inputs before reading, including FIFO metadata."""
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode):raise ValueError('nonregular raw member')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(stream.fileno())
        def observation(row):
            return (row.st_dev, row.st_ino, row.st_mode, row.st_size, row.st_mtime_ns, row.st_ctime_ns)
        if not stat.S_ISREG(opened.st_mode) or observation(before) != observation(opened):
            raise ValueError('raw member changed before read')
        file_cap = MAX_FILE_BYTES
        total_cap = budget.remaining if budget is not None else file_cap
        cap = min(file_cap, total_cap)
        if opened.st_size > cap:
            reason = 'exceeds per-file cap' if file_cap <= total_cap else 'exceeds aggregate cap'
            raise ValueError(reason)
        raw = stream.read(cap + 1);after = os.fstat(stream.fileno())
        if len(raw) > cap:
            reason = 'exceeds per-file cap' if file_cap <= total_cap else 'exceeds aggregate cap'
            raise ValueError(reason)
    if observation(opened) != observation(after):raise ValueError('raw member changed during read')
    if budget is not None:budget.remaining -= len(raw)
    return raw, stat.S_IMODE(after.st_mode)


def scan(path):
    rows = {};contents = {};budget = CaptureBudget(MAX_TOTAL_BYTES)
    def failed(error):raise error
    for parent, dirs, files in os.walk(path, followlinks=False, onerror=failed):
        for name in dirs+files:
            member = Path(parent)/name;key = member.relative_to(path).as_posix()
            if key == 'view.json':continue
            mode = member.lstat().st_mode
            if stat.S_ISDIR(mode):rows[key] = dict(type='directory', mode=stat.S_IMODE(mode))
            elif stat.S_ISLNK(mode):
                target = os.readlink(member);contents[key] = os.fsencode(target)
                rows[key] = dict(type='symlink', mode=stat.S_IMODE(mode), target=target, sha256=digest(contents[key]))
            elif stat.S_ISREG(mode):
                raw, permissions = regular(member, budget);contents[key] = raw
                rows[key] = dict(type='file', mode=permissions, sha256=digest(raw))
            else:raise ValueError('nonregular raw artifact: '+key)
    return rows, contents


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:raise ValueError('duplicate raw metadata key')
        result[key] = value
    return result


def verify_raw(path, expected):
    """Bind to independent expected facts; return content facts, not authority."""
    from .binding import ExpectedSource, check_receipt
    if not isinstance(expected, ExpectedSource):raise ValueError('independent ExpectedSource required')
    path = physical(path)
    if not path.is_dir() or stat.S_IMODE(path.stat().st_mode) != 0o555:raise ValueError('raw root mode/type differs')
    raw, mode = regular(path/'view.json')
    if mode != 0o444:raise ValueError('raw metadata mode differs')
    record = json.loads(raw, object_pairs_hook=unique)
    if (not isinstance(record, dict) or set(record) != {'schema', 'source', 'files', 'receipt', 'execution'} or
            record['schema'] != SCHEMA or record['source'] != expected.record()):
        raise ValueError('raw source expectation differs')
    receipt = base64.b64decode(record['receipt'], validate=True)
    qualification = check_receipt(receipt, expected)
    actual, contents = scan(path)
    files = record['files']
    if not isinstance(files, dict):raise ValueError('invalid raw files map')
    modes = {n:row['source_mode'] for n, row in files.items()}
    types = {n:row['type'] for n, row in files.items()}
    rows = raw_layout(contents, modes, types)
    if files != {n:row for n,row in rows.items() if row['type'] != 'directory'}:
        raise ValueError('raw source manifest differs')
    view = {n:{k:v for k,v in row.items() if k != 'source_mode'} for n,row in rows.items()}
    if actual != view:raise ValueError('raw content/type/mode inventory differs')
    if source_identity(contents, expected.commit, modes, types) != expected.generation:
        raise ValueError('raw source generation differs')
    # The current landed receipt qualifies only regular members. Pure layout
    # link support cannot manufacture a new provenance/qualification format.
    for name, value in contents.items():
        if types[name] != 'file' or qualification['manifest'].get(name) != dict(
                sha256=digest(value), executable=bool(modes[name] & 0o111)):
            raise ValueError('raw member differs from original qualified manifest')
    identity = digest(encoded({k:v for k,v in record.items() if k != 'execution'}))
    if record['execution'] != identity:raise ValueError('raw execution digest differs')
    return dict(source=expected.record(), execution=identity)


def write_raw(destination, contents, modes, types, receipt, expected):
    """Internal producer sink; exclusive destination, no selector publication."""
    destination = physical(destination);physical(destination.parent)
    if destination.exists():raise ValueError('raw destination already exists')
    rows = raw_layout(contents, modes, types)
    record = dict(schema=SCHEMA, source=expected.record(),
                  files={n:r for n,r in rows.items() if r['type'] != 'directory'},
                  receipt=base64.b64encode(receipt).decode())
    record['execution'] = digest(encoded(record))
    stage = Path(tempfile.mkdtemp(prefix='.raw-worker-', dir=destination.parent))
    try:
        for name, row in rows.items():
            target = stage/name;target.parent.mkdir(parents=True, exist_ok=True)
            if row['type'] == 'directory':target.mkdir(exist_ok=True)
            elif row['type'] == 'symlink':target.symlink_to(row['target'])
            else:target.write_bytes(contents[name]);target.chmod(row['mode'])
        (stage/'view.json').write_bytes(encoded(record));(stage/'view.json').chmod(0o444)
        for name,row in sorted(rows.items(), key=lambda item:len(Path(item[0]).parts), reverse=True):
            if row['type'] == 'directory':(stage/name).chmod(0o555)
        stage.chmod(0o555);verify_raw(stage, expected)
        # Existing reviewed RENAME_NOREPLACE helper; no replacing even an empty
        # directory installed by another producer during staging.
        from landing import relocate
        relocate(stage, destination)
        return verify_raw(destination, expected)
    finally:
        if stage.exists():
            for parent,_,_ in os.walk(stage, followlinks=False):Path(parent).chmod(0o755)
            shutil.rmtree(stage)
