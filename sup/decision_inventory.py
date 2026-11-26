"""Central decision inventory: hashes plus explicit absence, never mtime merging."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64
import csv
import fcntl
import hashlib
import json
import os
import re
import sys
import tempfile
from contextlib import nullcontext
from dataclasses import dataclass
from types import MappingProxyType
from pathlib import Path
PATTERN=re.compile(r'(?:github-ci-only-(?:task-)?(?!.*\.tmp$)[A-Za-z0-9._-]+|squash-[0-9]+|owner-continue-[0-9]+|owner-approved-github-[0-9]+|packet-amendment-[0-9]+\.json|no-light-gate-codes|fix-round-limit|focus-only.txt|prep-first.txt)')
INVENTORY_BYTES=1024*1024;DECISION_BYTES=64*1024  # Bound the manifest and each decision record.
OWNER_WIRE_BYTES=18*1024*1024
OWNER_CHECKPOINT_BYTES=64*1024
OWNER_TELEGRAM_BYTES=1024*1024
OWNER_TELEGRAM_TOTAL_BYTES=4*1024*1024
# LIBRARY_ADMISSION: JSON validation | json@3.12 | loads/object_pairs_hook |
#     Python 3.12 json docs checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Base64 transport | base64@3.12 | encode/decode(validate) |
#     Python 3.12 base64 docs checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Hashing | hashlib@3.12 | sha256 |
#     Python 3.12 hashlib docs checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Chain parsing | csv@3.12 | csv.reader |
#     Python 3.12 csv docs checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Bounded reads | repair_lifecycle@11502d5 | records.read |
#     source checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Ledger locks | owner_record@11502d5 | locked |
#     source checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Dynamic loading | importlib@3.12 | util.spec_from_file_location |
#     Python 3.12 importlib docs checked 2026-11-25 | sup/decision_inventory.py
# LIBRARY_ADMISSION: Wire schema validation | jsonschema@4.10.3 | Draft202012Validator |
#     versioned validate documentation checked 2026-11-25 | sup/decision_inventory.py

def _unique_json_object(pairs):
    result={}
    for key,value in pairs:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key]=value
    return result

def _reject_json_constant(value):
    raise ValueError('invalid JSON constant: '+value)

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

def _inventory_components(record):
    if not isinstance(record,dict):
        raise InventoryUnavailable('invalid decision inventory')
    files=record.get('files')
    generation=record.get('generation')
    if (type(record.get('version')) is not int or record['version']!=1 or
            not isinstance(files,dict) or not isinstance(generation,str) or
            any(not isinstance(name,str) or not PATTERN.fullmatch(name) or
                not isinstance(value,str) for name,value in files.items()) or
            snapshot_digest(files)!=generation):
        raise InventoryUnavailable('invalid decision inventory')
    return files,generation

def read_view(state,*,locked=False):
    state=Path(state)
    try:
        with (nullcontext() if locked else (state/'.claimlock.mutex').open('a')) as lock:
            if lock:fcntl.flock(lock,fcntl.LOCK_EX)
            from repair_lifecycle.records import read;record=json.loads(read(state/'decision-inventory.json',INVENTORY_BYTES))
            files,generation=_inventory_components(record)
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
def complete_snapshot(state):
    """Capture decision bytes and their complete current owner evidence generation."""
    state=Path(state)
    try:
        import importlib.util
        tasks=Path(os.environ.get('PILOT_EVIDENCE_TASKS','/home/khalid/work/codex-tasks'))
        ledger=Path(os.environ.get('BALOOT_OWNER_LEDGER',
                                   os.environ.get('LEDGER',str(tasks/'claude-ledger.md'))))
        chain=Path(os.environ.get('OWNER_CHAIN',str(tasks/'owner-answers.chain.tsv')))
        checkpoint=Path(os.environ.get('OWNER_CHAIN_CHECKPOINT',str(chain)+'.checkpoint.json'))
        module_path=Path(__file__).resolve().with_name('owner-ledger-chain.py')
        from owner_record import locked,MAX_LEDGER_BYTES,MAX_CHAIN_BYTES
        spec=importlib.util.spec_from_file_location('decision_owner_chain',module_path)
        owner=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(owner)
        from repair_lifecycle.records import read
        from owner_channel import MARKER
        with locked(str(ledger)+'.owner-record.lock'):
            chain_fd=os.open(chain.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                fcntl.flock(chain_fd,fcntl.LOCK_EX)
                with (state/'.claimlock.mutex').open('a') as decision_lock:
                    fcntl.flock(decision_lock,fcntl.LOCK_EX)
                    files=snapshot_locked(state)['files']
                    if not files:
                        raise ValueError('decision inventory is empty')
                    if len(json.dumps(files,sort_keys=True).encode('utf-8'))>INVENTORY_BYTES:
                        raise ValueError('decision manifest exceeds limit')
                    if any(len(base64.b64decode(value,validate=True))>DECISION_BYTES
                           for value in files.values()):
                        raise ValueError('decision record exceeds limit')
                    ledger_raw=read(ledger,MAX_LEDGER_BYTES)
                    chain_raw=read(chain,MAX_CHAIN_BYTES)
                    checkpoint_raw=read(checkpoint,OWNER_CHECKPOINT_BYTES)
                    if ledger_raw is None or chain_raw is None or checkpoint_raw is None:
                        raise ValueError('owner evidence missing')
                    ledger_text=ledger_raw.decode('utf-8',errors='strict')
                    chain_text=chain_raw.decode('utf-8',errors='strict')
                    checkpoint_text=checkpoint_raw.decode('utf-8',errors='strict')
                    json.loads(checkpoint_text,object_pairs_hook=_unique_json_object,
                               parse_constant=_reject_json_constant)
                    rows=owner.inventory(ledger_text,owner.seed_plan(chain_text))
                    head=owner.checkpoint_head(checkpoint,read=lambda path: checkpoint_raw)
                    owner.verify(chain_text,rows,expected_head=head)
                    chain_rows=owner.decode(chain_text)
                    receipts=_snapshot_receipts(state,ledger_text,chain_rows,read)
                    files_digest=snapshot_digest(files)
                    evidence=dict(ledger_b64=base64.b64encode(ledger_raw).decode('ascii'),
                        chain_b64=base64.b64encode(chain_raw).decode('ascii'),
                        checkpoint_b64=base64.b64encode(checkpoint_raw).decode('ascii'),
                        telegram_receipts=receipts)
                    evidence['generation']=hashlib.sha256(json.dumps(evidence,sort_keys=True,
                        separators=(',',':'),ensure_ascii=False).encode('utf-8')).hexdigest()
                    result=dict(version=1,generation=files_digest,files=files,owner_evidence=evidence)
                    if len(json.dumps(result,ensure_ascii=False).encode('utf-8'))>OWNER_WIRE_BYTES:
                        raise ValueError('owner snapshot exceeds limit')
                    return result
            finally:
                os.close(chain_fd)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,ImportError,RecursionError,csv.Error) as exc:
        raise InventoryUnavailable('owner evidence invalid') from exc

def _snapshot_receipts(state,ledger_text,rows,read):
    import owner_channel
    marker=owner_channel.MARKER
    update_ids={match.group(1) for match in marker.finditer(ledger_text)}
    if any(not update_id.isascii() or not update_id.isdecimal() or
           str(int(update_id))!=update_id for update_id in update_ids):
        raise ValueError('owner receipt id is noncanonical')
    update_ids=sorted(update_ids,key=int)
    receipts={}
    total=0
    for update_id in update_ids:
        archive=read(state/'owner-telegram'/f'{update_id}.json',OWNER_TELEGRAM_BYTES)
        if archive is None:
            raise ValueError('owner receipt missing')
        total+=len(archive)
        if total>OWNER_TELEGRAM_TOTAL_BYTES:
            raise ValueError('owner receipts exceed limit')
        receipts[update_id]=base64.b64encode(archive).decode('ascii')
    archive_bytes={key:base64.b64decode(value,validate=True)
                   for key,value in receipts.items()}
    for row in rows:
        owner_channel.require(json.loads(row[4]),rows,state=state,
            read_file=lambda path,missing=None: archive_bytes.get(path.stem,missing)
            if path.parent.name=='owner-telegram' else read(path,4*1024*1024,missing=missing),
            selected_span=row[1])
    return receipts

def reconcile(state,record):
    from pr_lifecycle import save
    state=Path(state);files=record['files']
    if record.get('version')!=1 or not isinstance(files,dict) or any(not PATTERN.fullmatch(n) for n in files):raise ValueError('invalid decision inventory')
    if snapshot_digest(files)!=record['generation']:raise ValueError('inventory generation differs')
    decoded={name:base64.b64decode(raw,validate=True) for name,raw in files.items()}
    with (state/'.claimlock.mutex').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        # Invalidate first: interruption never leaves a verified partial generation.
        (state/'decision-owner-evidence.binding.json').unlink(missing_ok=True)
        (state/'decision-inventory.json').unlink(missing_ok=True)
        (state/'decision-owner-evidence.json').unlink(missing_ok=True)
        for path in state.iterdir():
            if PATTERN.fullmatch(path.name) and path.name not in files:path.unlink()
        for name,raw in decoded.items():
            fd,tmp=tempfile.mkstemp(dir=state,prefix='.decision-')
            try:
                with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
                os.replace(tmp,state/name)
            finally:
                if os.path.exists(tmp):os.unlink(tmp)
        evidence=record.get('owner_evidence')
        if evidence is not None:
            if not isinstance(evidence,dict):
                raise ValueError('owner evidence is invalid')
            save(state/'decision-owner-evidence.json',evidence)
        inventory={key:record[key] for key in ('version','generation','files')}
        save(state/'decision-inventory.json',inventory)

def _decode_owner_b64(value,limit):
    if not isinstance(value,str):
        raise ValueError('owner evidence base64 must be text')
    decoded=base64.b64decode(value,validate=True)
    if base64.b64encode(decoded).decode('ascii')!=value or len(decoded)>limit:
        raise ValueError('owner evidence base64 is noncanonical or oversized')
    return decoded

def read_worker_evidence(state,record,read_file=None,*,locked=False,check_publication=True):
    """Validate the complete transferred owner generation and decision snapshot."""
    try:
        from jsonschema import Draft202012Validator
        schema={
            'type':'object','additionalProperties':False,
            'required':['version','generation','files','owner_evidence'],
            'properties':{
                'version':{'const':1},'generation':{'type':'string'},
                'files':{'type':'object','additionalProperties':{'type':'string'}},
                'owner_evidence':{
                    'type':'object','additionalProperties':False,
                    'required':['generation','ledger_b64','chain_b64','checkpoint_b64','telegram_receipts'],
                    'properties':{
                        'generation':{'type':'string'},'ledger_b64':{'type':'string'},
                        'chain_b64':{'type':'string'},'checkpoint_b64':{'type':'string'},
                        'telegram_receipts':{
                            'type':'object','additionalProperties':{'type':'string'}}}}}
        }
        errors=list(Draft202012Validator(schema).iter_errors(record))
        if errors or type(record.get('version')) is not int:
            raise ValueError('owner evidence schema invalid')
        files,generation=_inventory_components(record)
        if not files or len(json.dumps(files,sort_keys=True).encode('utf-8'))>INVENTORY_BYTES:
            raise ValueError('decision inventory empty or oversized')
        for name,encoded in files.items():
            if not PATTERN.fullmatch(name):
                raise ValueError('invalid decision name')
            _decode_owner_b64(encoded,DECISION_BYTES)
        evidence=record['owner_evidence']
        evidence_body={key:value for key,value in evidence.items() if key!='generation'}
        digest=hashlib.sha256(json.dumps(evidence_body,sort_keys=True,separators=(',',':'),
            ensure_ascii=False).encode('utf-8')).hexdigest()
        if evidence['generation']!=digest:
            raise ValueError('owner evidence generation differs')
        ledger_raw=_decode_owner_b64(evidence['ledger_b64'],4*1024*1024)
        chain_raw=_decode_owner_b64(evidence['chain_b64'],4*1024*1024)
        checkpoint_raw=_decode_owner_b64(evidence['checkpoint_b64'],OWNER_CHECKPOINT_BYTES)
        ledger=ledger_raw.decode('utf-8',errors='strict')
        chain=chain_raw.decode('utf-8',errors='strict')
        from owner_channel import MARKER
        markers=MARKER.findall(ledger)
        ids={match[0] for match in markers}
        if not ids or any(not uid.isascii() or not uid.isdecimal() or int(uid)<=0 or
                          str(int(uid))!=uid for uid in ids):
            raise ValueError('owner receipt marker invalid')
        receipts=evidence['telegram_receipts']
        if set(receipts)!=ids:
            raise ValueError('owner receipt set differs')
        total=0
        decoded_receipts={}
        for uid,encoded in receipts.items():
            raw=_decode_owner_b64(encoded,OWNER_TELEGRAM_BYTES)
            total+=len(raw)
            decoded_receipts[uid]=raw
        if total>OWNER_TELEGRAM_TOTAL_BYTES:
            raise ValueError('owner receipts exceed limit')
        for uid,_,_,expected_raw,_ in markers:
            raw=decoded_receipts[uid]
            if hashlib.sha256(raw).hexdigest()!=expected_raw:
                raise ValueError('owner receipt digest differs')
        module_path=Path(__file__).resolve().with_name('owner-ledger-chain.py')
        spec=__import__('importlib.util',fromlist=['util']).spec_from_file_location(
            'decision_owner_chain',module_path)
        owner=__import__('importlib.util',fromlist=['util']).module_from_spec(spec)
        spec.loader.exec_module(owner)
        rows=owner.inventory(ledger,owner.seed_plan(chain))
        checkpoint=json.loads(checkpoint_raw.decode('utf-8',errors='strict'),
            object_pairs_hook=_unique_json_object,parse_constant=_reject_json_constant)
        if not isinstance(checkpoint,dict) or not isinstance(checkpoint.get('head'),str):
            raise ValueError('owner checkpoint invalid')
        chain_rows=owner.decode(chain)
        owner.verify(chain,rows,expected_head=checkpoint['head'])
        state=Path(state)
        if read_file is None:
            from repair_lifecycle.records import read
            provider=lambda path,limit,missing=None: read(path,limit,missing=missing)
        else:
            provider=lambda path,limit,missing=None: read_file(path,missing=missing)
        inventory_raw=None
        sidecar_raw=None
        if check_publication:
            inventory_raw=provider(state/'decision-inventory.json',INVENTORY_BYTES,missing=None)
            sidecar_raw=provider(state/'decision-owner-evidence.json',OWNER_WIRE_BYTES,missing=None)
            if (not isinstance(inventory_raw,bytes) or not isinstance(sidecar_raw,bytes) or
                    len(inventory_raw)>INVENTORY_BYTES or len(sidecar_raw)>OWNER_WIRE_BYTES):
                raise ValueError('worker evidence publication missing')
            installed_inventory=json.loads(inventory_raw.decode('utf-8'),object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant)
            installed_evidence=json.loads(sidecar_raw.decode('utf-8'),object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant)
            _inventory_components(installed_inventory)
            if installed_inventory!={'version':1,'generation':generation,'files':files}:
                raise ValueError('worker decision inventory differs')
            if installed_evidence!=evidence:
                raise ValueError('worker owner evidence differs')
            for name,encoded in files.items():
                actual=provider(state/name,DECISION_BYTES,missing=None)
                if (not isinstance(actual,bytes) or len(actual)>DECISION_BYTES or
                        actual!=_decode_owner_b64(encoded,DECISION_BYTES)):
                    raise ValueError('worker decision file differs')
        return dict(record=record,rows=rows,chain_rows=chain_rows,receipts=decoded_receipts,
            inventory_raw=inventory_raw,evidence_raw=sidecar_raw)
    except ImportError:
        raise

def reconcile_worker(state,record):
    """Validate and publish a worker snapshot, binding its exact two payloads last."""
    try:
        read_worker_evidence(state,record,check_publication=False)
        reconcile(state,record)
        from pr_lifecycle import save
        state=Path(state)
        with (state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            inventory=(state/'decision-inventory.json').read_bytes()
            evidence=(state/'decision-owner-evidence.json').read_bytes()
            installed=json.loads(inventory)
            if installed.get('generation')!=record['generation']:
                raise ValueError('decision inventory changed during reconcile')
            # LIBRARY_ADMISSION: exception | decision-generation binding record | candidates: sqlite3 transactions
            #     (decision 30), jsonschema 4.10.3, tempfile/os.replace via existing pr_lifecycle.save | sqlite3 cannot
            #     cover the need because the P0-44 wire contract and every reader (decision_inventory.read_view,
            #     claim_snapshot, central_snapshot, decision-sync.sh) consume decision-inventory.json and
            #     decision-owner-evidence.json as separate files whose bytes must stay exactly as P0-44 publishes
            #     them; jsonschema validates shape, not publication ordering | specification: POSIX rename(2) atomic
            #     replace and the P0-44 envelope contract (spec-P0-44, PR #472) | edge-case and bypass tests:
            #     interrupted reconcile after each step (no binding, binding only, sidecar only, inventory only),
            #     stale binding next to new inventory, replaced sidecar, concurrent publish_current between reconcile
            #     and binding write | approver: non-author spec reviewer, recorded in the PR before push
            save(state/'decision-owner-evidence.binding.json',{
                'inventory_sha256':hashlib.sha256(inventory).hexdigest(),
                'evidence_sha256':hashlib.sha256(evidence).hexdigest()})
    except (ImportError,ValueError,OSError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        print('REFUSE sync: owner evidence invalid',file=sys.stderr)
        raise InventoryUnavailable('owner evidence invalid') from exc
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
    if op=='snapshot':
        try:
            print(json.dumps(complete_snapshot(state)))
        except InventoryUnavailable:
            print('REFUSE sync: owner evidence invalid',file=sys.stderr)
            sys.exit(1)
    elif op=='publish-current':
        locked='--locked' in sys.argv[3:]
        publish_current(state,locked=locked)
    elif op=='run':
        args=sys.argv[3:]
        locked=bool(args and args[0]=='--locked')
        if locked:args=args[1:]
        if not args or args[0]!='--':sys.exit('run requires -- <command>')
        sys.exit(run_mutation(state,args[1:],locked=locked))
    elif op=='reconcile':
        try:
            raw=sys.stdin.buffer.read(OWNER_WIRE_BYTES+1)
            if len(raw)>OWNER_WIRE_BYTES:
                raise ValueError('owner wire exceeds bound')
            record=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique_json_object,
                parse_constant=_reject_json_constant)
            reconcile_worker(state,record)
        except (ValueError,OSError,TypeError,KeyError,AttributeError,
                RecursionError,InventoryUnavailable):
            if not isinstance(sys.exc_info()[1],InventoryUnavailable):
                print('REFUSE sync: owner evidence invalid',file=sys.stderr)
            sys.exit(1)
    elif op=='verify':sys.exit(0 if verified(state,sys.argv[3]) else 1)
