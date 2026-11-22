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
from contextlib import nullcontext
from dataclasses import dataclass
from types import MappingProxyType
from pathlib import Path
PATTERN=re.compile(r'(?:github-ci-only-(?:task-)?(?!.*\.tmp$)[A-Za-z0-9._-]+|squash-[0-9]+|owner-continue-[0-9]+|owner-approved-github-[0-9]+|packet-amendment-[0-9]+\.json|no-light-gate-codes|fix-round-limit|focus-only.txt|prep-first.txt)')
INVENTORY_BYTES=1024*1024;DECISION_BYTES=64*1024  # Bound the manifest and each decision record.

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

def read_view(state,*,locked=False):
    state=Path(state)
    try:
        with (nullcontext() if locked else (state/'.claimlock.mutex').open('a')) as lock:
            if lock:fcntl.flock(lock,fcntl.LOCK_EX)
            from repair_lifecycle.records import read;record=json.loads(read(state/'decision-inventory.json',INVENTORY_BYTES))
            if not isinstance(record,dict):
                raise InventoryUnavailable('invalid decision inventory')
            files=record.get('files')
            generation=record.get('generation')
            if (type(record.get('version')) is not int or record['version']!=1 or
                    not isinstance(files,dict) or not isinstance(generation,str) or
                    any(not isinstance(n,str) or not PATTERN.fullmatch(n) or not isinstance(v,str) for n,v in files.items()) or
                    snapshot_digest(files)!=generation):
                raise InventoryUnavailable('invalid decision inventory')
            disk={p.name:p for p in state.iterdir() if PATTERN.fullmatch(p.name)}
            if any(p.is_symlink() or not p.is_file() for p in disk.values()):raise InventoryUnavailable('invalid decision file')
            if set(disk)!=set(files):
                raise InventoryUnavailable('decision inventory is incomplete')
            decoded={}
            for name,encoded in files.items():
                try: expected=base64.b64decode(encoded,validate=True)
                except (ValueError,base64.binascii.Error) as exc:
                    raise InventoryUnavailable('invalid decision bytes') from exc
                actual=read(disk[name],DECISION_BYTES)
                if actual!=expected:
                    raise InventoryUnavailable('decision bytes differ')
                decoded[name]=actual
            frozen=MappingProxyType(decoded)
            return DecisionView(generation,frozen,frozen)
    except InventoryUnavailable:
        raise
    except RecursionError as exc:
        raise InventoryUnavailable('invalid decision inventory') from exc
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        raise InventoryUnavailable('decision inventory unavailable') from exc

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
def reconcile(state,record):
    from pr_lifecycle import save
    state=Path(state);files=record['files']
    if record.get('version')!=1 or not isinstance(files,dict) or any(not PATTERN.fullmatch(n) for n in files):raise ValueError('invalid decision inventory')
    if snapshot_digest(files)!=record['generation']:raise ValueError('inventory generation differs')
    decoded={name:base64.b64decode(raw,validate=True) for name,raw in files.items()}
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        # Invalidate first: interruption never leaves a verified partial generation.
        (state/'decision-inventory.json').unlink(missing_ok=True)
        for path in state.iterdir():
            if PATTERN.fullmatch(path.name) and path.name not in files:path.unlink()
        for name,raw in decoded.items():
            fd,tmp=tempfile.mkstemp(dir=state,prefix='.decision-')
            try:
                with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
                os.replace(tmp,state/name)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        save(state/'decision-inventory.json',record)
def snapshot_digest(files):return hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
def publish_current(state,write_callback=None,*,locked=False):
    """Mutate, capture and atomically publish one decision generation."""
    from pr_lifecycle import save
    state=Path(state)
    def publish():
        manifest=state/'decision-inventory.json'
        try:
            if write_callback is not None:write_callback()
            record=snapshot_locked(state)
            if record.get('version')!=1 or not isinstance(record.get('files'),dict) or snapshot_digest(record['files'])!=record['generation']:
                raise ValueError('invalid decision inventory')
            save(manifest,record)
            return record
        except BaseException:
            # A partial mutation cannot retain a manifest for older decision bytes.
            manifest.unlink(missing_ok=True)
            raise
    if locked:return publish()
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return publish()

def run_mutation(state,command,*,locked=False):
    """Run a shell mutation under the decision lock and publish on success."""
    import subprocess
    state=Path(state)
    def run():
        try:result=subprocess.run(command,check=False)
        except OSError:
            (state/'decision-inventory.json').unlink(missing_ok=True)
            print('decision mutation command unavailable; refusing',file=sys.stderr)
            return 1
        if result.returncode:
            (state/'decision-inventory.json').unlink(missing_ok=True)
            return result.returncode
        try:publish_current(state,locked=True)
        except Exception:
            print('decision inventory publication failed; refusing',file=sys.stderr)
            return 1
        return 0
    if locked:return run()
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        return run()
def verified(state,name):
    try:
        state=Path(state);record=json.loads((state/'decision-inventory.json').read_text());raw=(state/name).read_bytes()
        return not (state/name).is_symlink() and record['generation']==snapshot_digest(record['files']) and record['files'].get(name)==base64.b64encode(raw).decode()
    except (OSError,ValueError,KeyError):return False
if __name__=='__main__':
    op,state=sys.argv[1:3]
    if op=='snapshot':print(json.dumps(snapshot(state)))
    elif op=='publish-current':
        locked='--locked' in sys.argv[3:]
        publish_current(state,locked=locked)
    elif op=='run':
        args=sys.argv[3:]
        locked=bool(args and args[0]=='--locked')
        if locked:args=args[1:]
        if not args or args[0]!='--':sys.exit('run requires -- <command>')
        sys.exit(run_mutation(state,args[1:],locked=locked))
    elif op=='reconcile':reconcile(state,json.load(sys.stdin))
    elif op=='verify':sys.exit(0 if verified(state,sys.argv[3]) else 1)
