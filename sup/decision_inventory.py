"""Central decision inventory: hashes plus explicit absence, never mtime merging."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,fcntl,hashlib,json,os,re,sys,tempfile
from dataclasses import dataclass
from types import MappingProxyType
from pathlib import Path
PATTERN=re.compile(r'(?:github-ci-only-(?:task-)?[A-Za-z0-9._-]+|squash-[0-9]+|owner-continue-[0-9]+|owner-approved-github-[0-9]+|packet-amendment-[0-9]+\.json|no-light-gate-codes|fix-round-limit|focus-only.txt|prep-first.txt)')
MAX_INVENTORY_BYTES=256*1024

class InventoryUnavailable(ValueError):
    """The published inventory cannot establish a complete decision view."""

@dataclass(frozen=True)
class DecisionView:
    generation: str
    decisions: object
    inventory: object

    def lookup(self,name):
        if not isinstance(name,str) or not PATTERN.fullmatch(name):
            raise ValueError('invalid decision name')
        return self.decisions.get(name)

    def is_absent(self,name):
        if not isinstance(name,str) or not PATTERN.fullmatch(name):
            raise ValueError('invalid decision name')
        return name not in self.inventory

def read_view(state,repair_stale=False):
    state=Path(state)
    try:
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            return read_view_locked(state,repair_stale=repair_stale)
    except InventoryUnavailable:
        raise
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        raise InventoryUnavailable('decision inventory unavailable') from exc

def read_view_locked(state,repair_stale=False):
    """Read or publish a verified view while the caller holds the mutex."""
    state=Path(state)
    try:
        inventory=state/'decision-inventory.json'
        if inventory.is_symlink():
            raise InventoryUnavailable('invalid decision inventory')
        if not inventory.exists():
            reconcile_locked(state,snapshot_locked(state))
        metadata=inventory.lstat()
        if not inventory.is_file() or metadata.st_size>MAX_INVENTORY_BYTES:
            raise InventoryUnavailable('invalid decision inventory')
        try:
            record=json.loads(inventory.read_bytes())
        except (ValueError,TypeError) as exc:
            if repair_stale:
                reconcile_locked(state,snapshot_locked(state))
                return read_view_locked(state)
            raise InventoryUnavailable('invalid decision inventory') from exc
        if not isinstance(record,dict):
            if repair_stale:
                reconcile_locked(state,snapshot_locked(state))
                return read_view_locked(state)
            raise InventoryUnavailable('invalid decision inventory')
        files=record.get('files')
        generation=record.get('generation')
        if (type(record.get('version')) is not int or record['version']!=1 or
                not isinstance(files,dict) or not isinstance(generation,str) or
                any(not isinstance(n,str) or not PATTERN.fullmatch(n) or not isinstance(v,str) for n,v in files.items()) or
                snapshot_digest(files)!=generation):
            if repair_stale:
                reconcile_locked(state,snapshot_locked(state))
                return read_view_locked(state)
            raise InventoryUnavailable('invalid decision inventory')
        disk={}
        for path in state.iterdir():
            if not PATTERN.fullmatch(path.name):
                continue
            if path.is_symlink() or not path.is_file():
                raise InventoryUnavailable('invalid decision file')
            disk[path.name]=path
        if set(disk)!=set(files):
            if repair_stale:
                reconcile_locked(state,snapshot_locked(state))
                return read_view_locked(state)
            raise InventoryUnavailable('decision inventory is incomplete')
        decoded={}
        for name,encoded in files.items():
            try: expected=base64.b64decode(encoded,validate=True)
            except (ValueError,base64.binascii.Error) as exc:
                if repair_stale:
                    reconcile_locked(state,snapshot_locked(state))
                    return read_view_locked(state)
                raise InventoryUnavailable('invalid decision bytes') from exc
            actual=disk[name].read_bytes()
            if actual!=expected:
                if repair_stale:
                    reconcile_locked(state,snapshot_locked(state))
                    return read_view_locked(state)
                raise InventoryUnavailable('decision bytes differ')
            decoded[name]=actual
        frozen=MappingProxyType(decoded)
        return DecisionView(generation,frozen,frozen)
    except InventoryUnavailable:
        raise
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        raise InventoryUnavailable('decision inventory unavailable') from exc

def capture_view(state,lock_held=False,repair_stale=False):
    """Validate a stable private copy without acquiring the caller's mutex."""
    state=Path(state); sources={}
    try:
        for path in state.iterdir():
            if path.name=='decision-inventory.json' or PATTERN.fullmatch(path.name):
                before=path.lstat()
                if not path.is_file() or path.is_symlink():raise InventoryUnavailable('invalid decision member')
                if path.name=='decision-inventory.json' and before.st_size>MAX_INVENTORY_BYTES:
                    raise InventoryUnavailable('invalid decision inventory')
                raw=path.read_bytes();after=path.lstat()
                identity=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                if identity(before)!=identity(after):raise InventoryUnavailable('decision member changed during capture')
                sources[path.name]=(identity(after),raw)
        if 'decision-inventory.json' not in sources:
            if not any(PATTERN.fullmatch(name) for name in sources):
                empty=MappingProxyType({})
                return DecisionView(snapshot_digest({}),empty,empty)
            # read_view owns the writer mutex and publishes through the normal
            # reconcile path. Retry capture only after that verified publish.
            (read_view_locked(state) if lock_held else read_view(state))
            return capture_view(state,lock_held=lock_held)
        with tempfile.TemporaryDirectory(prefix='decision-view-') as temp:
            staged=Path(temp)
            for name,(_,raw) in sources.items():(staged/name).write_bytes(raw)
            try:
                view=read_view(staged)
            except InventoryUnavailable as exc:
                if not repair_stale or str(exc) not in ('decision bytes differ','decision inventory is incomplete',
                                                          'invalid decision inventory','invalid decision bytes',
                                                          'decision inventory unavailable'):
                    raise
                # The publication is derived bookkeeping; rebuild it from
                # current decision sources, then capture the verified view.
                (read_view_locked(state,repair_stale=True) if lock_held else read_view(state,repair_stale=True))
                return capture_view(state,lock_held=lock_held)
        current={}
        for path in state.iterdir():
            if path.name=='decision-inventory.json' or PATTERN.fullmatch(path.name):
                before=path.lstat()
                if not path.is_file() or path.is_symlink():raise InventoryUnavailable('invalid decision member')
                raw=path.read_bytes();after=path.lstat()
                if identity(before)!=identity(after):raise InventoryUnavailable('decision member changed during capture')
                current[path.name]=(identity(after),raw)
        if current!=sources:raise InventoryUnavailable('decision set changed during capture')
        return view
    except InventoryUnavailable:raise
    except (OSError,ValueError,TypeError) as exc:raise InventoryUnavailable('decision inventory unavailable') from exc

def snapshot_view(state,files,selected,lock_held=False):
    """Repair and reconcile decision bookkeeping for a state snapshot."""
    view=capture_view(state,lock_held=lock_held,repair_stale=True)
    decision_names={name for name in files if PATTERN.fullmatch(name)}|set(view.inventory)
    for name in decision_names:
        if view.is_absent(name):files.pop(name,None)
        elif selected(name):
            raw=view.lookup(name)
            files[name]=dict(data=base64.b64encode(raw).decode(),sha256=hashlib.sha256(raw).hexdigest())
    return view

def snapshot(state):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return snapshot_locked(state)
def snapshot_locked(state):
    """Caller holds the stable decision-writer mutex for the entire inventory."""
    state=Path(state);files={}
    for path in sorted(state.iterdir()):
        if not PATTERN.fullmatch(path.name):continue
        if path.is_symlink() or not path.is_file():raise ValueError('invalid decision file')
        raw=path.read_bytes();files[path.name]=base64.b64encode(raw).decode()
    digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    return dict(version=1,generation=digest,files=files)
def reconcile_locked(state,record):
    """Publish an inventory while the caller holds the decision-writer mutex."""
    from pr_lifecycle import save
    state=Path(state);files=record['files']
    if record.get('version')!=1 or not isinstance(files,dict) or any(not isinstance(n,str) or not PATTERN.fullmatch(n) for n in files):raise ValueError('invalid decision inventory')
    if snapshot_digest(files)!=record['generation']:raise ValueError('inventory generation differs')
    decoded={name:base64.b64decode(raw,validate=True) for name,raw in files.items()}
    (state/'decision-inventory.json').unlink(missing_ok=True)
    for path in state.iterdir():
        if PATTERN.fullmatch(path.name) and path.name not in files:
            if path.is_symlink() or not path.is_file():raise ValueError('invalid decision file')
            path.unlink()
    for name,raw in decoded.items():
        fd,tmp=tempfile.mkstemp(dir=state,prefix='.decision-')
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(tmp,state/name)
        finally:
            if os.path.exists(tmp):os.unlink(tmp)
    save(state/'decision-inventory.json',record)
def reconcile(state,record):
    state=Path(state)
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        reconcile_locked(state,record)
def snapshot_digest(files):return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
def verified(state,name):
    try:
        state=Path(state);record=json.loads((state/'decision-inventory.json').read_text());raw=(state/name).read_bytes()
        return not (state/name).is_symlink() and record['generation']==snapshot_digest(record['files']) and record['files'].get(name)==base64.b64encode(raw).decode()
    except (OSError,ValueError,KeyError):return False
if __name__=='__main__':
    op,state=sys.argv[1:3]
    if op=='snapshot':print(json.dumps(snapshot(state)))
    elif op=='publish':
        from pr_lifecycle import save
        save(Path(state)/'decision-inventory.json',json.load(sys.stdin))
    elif op=='reconcile':reconcile(state,json.load(sys.stdin))
    elif op=='verify':sys.exit(0 if verified(state,sys.argv[3]) else 1)
