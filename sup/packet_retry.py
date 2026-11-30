"""Pilot-generated retry envelope binds immutable packet bytes to central receipt.

The central ledger is the authenticated transport's authority; caller-supplied
metadata is never accepted unless byte-identical to a centrally issued envelope.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import base64,json,re
from pathlib import Path
from plan_records import sha
from pr_lifecycle import save
from repair_lifecycle.records import read
FIELDS={'REQUEUED','GATE-MERGED','GATE-A1-DONE','PREVIOUS_PATCH_SHA256','PREVIOUS-ATTEMPT-PATCH'}
def validate_metadata(state,metadata):
    if not isinstance(metadata,dict) or not metadata or set(metadata)-FIELDS or any(not isinstance(v,str) or not v or '\n' in v for v in metadata.values()):raise ValueError('invalid retry metadata')
    if 'REQUEUED' in metadata and not re.fullmatch('[12]',metadata['REQUEUED']):raise ValueError('retry limit')
    for key in ('GATE-MERGED','GATE-A1-DONE'):
        if key in metadata and not re.fullmatch(r'(?:[1-9][0-9]*(?: [1-9][0-9]*)*)' if key=='GATE-MERGED' else r'A1-[0-9]+(?: A1-[0-9]+)*',metadata[key]):raise ValueError('invalid wait')
    if 'PREVIOUS_PATCH_SHA256' in metadata and not re.fullmatch('[0-9a-f]{64}',metadata['PREVIOUS_PATCH_SHA256']):raise ValueError('invalid patch hash')
    if 'PREVIOUS-ATTEMPT-PATCH' in metadata:
        path=Path(metadata['PREVIOUS-ATTEMPT-PATCH'])
        if path.parent.resolve()!=Path(state).resolve() or not path.name.startswith('wip-') or path.suffix!='.patch' or path.is_symlink() or sha(path.read_bytes())!=metadata.get('PREVIOUS_PATCH_SHA256'):raise ValueError('retry patch path/hash not retained under pilot custody')
def issue(state,raw,metadata):
    validate_metadata(state,metadata)
    row=dict(version=1,packet_sha256=sha(raw),metadata=metadata);digest=sha(json.dumps(row,sort_keys=True).encode());row['receipt']=digest
    root=Path(state)/'packet-retries';root.mkdir(exist_ok=True);save(root/(digest+'.json'),row)
    return row

def verify(state,raw,row):
    if not isinstance(row,dict) or set(row)!={'version','packet_sha256','metadata','receipt'} or type(row.get('version')) is not int or row['version']!=1 or row.get('packet_sha256')!=sha(raw):raise ValueError('retry envelope differs from central issuance')
    metadata=row['metadata'];validate_metadata(state,metadata)
    issued=dict(version=1,packet_sha256=sha(raw),metadata=metadata);digest=sha(json.dumps(issued,sort_keys=True).encode())
    if row['receipt']!=digest:raise ValueError('retry receipt identity mismatch')
    saved_bytes=read(Path(state)/'packet-retries'/(digest+'.json'),65536)
    if saved_bytes is None:
        raise FileNotFoundError(
            2, 'No such file or directory', Path(state)/'packet-retries'/(digest+'.json'))
    saved=json.loads(saved_bytes.decode('utf-8'))
    if saved!=row:raise ValueError('retry envelope differs from central issuance')
    if 'PREVIOUS-ATTEMPT-PATCH' in metadata and sha(Path(metadata['PREVIOUS-ATTEMPT-PATCH']).read_bytes())!=metadata.get('PREVIOUS_PATCH_SHA256'):raise ValueError('retained retry patch changed')
    return metadata

PREFIX=b'PILOT_RETRY: '
def unpack(state,raw):
    lines=raw.splitlines(keepends=True);refs=[line for line in lines if line.startswith(PREFIX)]
    if not refs:return raw,{}
    if len(refs)!=1:raise ValueError('duplicate retry envelope')
    row=json.loads(base64.b64decode(refs[0][len(PREFIX):].strip(),validate=True));original=b''.join(line for line in lines if not line.startswith(PREFIX))
    return original,verify(state,original,row)
def envelope(state,raw,baseline=None):
    if baseline is None:return raw
    original,prior=unpack(state,baseline);metadata=dict(prior)
    baseline_refs=[line for line in baseline.splitlines(keepends=True) if line.startswith(PREFIX)]
    candidate_refs=[line for line in raw.splitlines(keepends=True) if line.startswith(PREFIX)]
    if candidate_refs and candidate_refs!=baseline_refs:raise ValueError('retry altered existing envelope authority')
    candidate=b''.join(line for line in raw.splitlines(keepends=True) if not line.startswith(PREFIX))
    def split(data):
        fields={};kept=[]
        for line in data.splitlines(keepends=True):
            key=line.partition(b':')[0].decode(errors='replace')
            if key in FIELDS:fields[key]=line.partition(b':')[2].decode().strip()
            else:kept.append(line)
        return b''.join(kept),fields
    body,fields=split(candidate);before,old=split(original)
    if body!=before:raise ValueError('retry changed immutable task bytes; new admission required')
    for key,value in fields.items():
        if key in ('GATE-MERGED','GATE-A1-DONE') and not set((prior.get(key,old.get(key,''))).split())<=set(value.split()):raise ValueError('retry removed an admitted prerequisite')
        if value!=old.get(key):metadata[key]=value
    if not metadata:return original
    row=issue(state,original,metadata)
    lines=original.splitlines(keepends=True)
    if not lines or not lines[0].endswith(b'\n'):raise ValueError('packet needs header newline')
    return lines[0]+PREFIX+base64.b64encode(json.dumps(row,sort_keys=True).encode())+b'\n'+b''.join(lines[1:])

def effective(state,raw):
    original,metadata=unpack(state,raw)
    kept=[line for line in original.splitlines(keepends=True) if line.partition(b':')[0].decode(errors='replace') not in metadata]
    return kept[0]+b''.join((k+': '+v+'\n').encode() for k,v in metadata.items())+b''.join(kept[1:]) if kept else original
if __name__=='__main__':
    import sys
    op,state,*args=sys.argv[1:]
    if op=='stream':
        data=json.load(sys.stdin)
        sys.stdout.buffer.write(envelope(state,base64.b64decode(data['candidate']),base64.b64decode(data['baseline'])))
    elif op=='receive':
        raw=sys.stdin.buffer.read();lines=raw.splitlines(keepends=True);refs=[line for line in lines if line.startswith(PREFIX)]
        if refs:
            if len(refs)!=1:raise ValueError('ambiguous central retry response')
            row=json.loads(base64.b64decode(refs[0][len(PREFIX):].strip(),validate=True));original=b''.join(line for line in lines if not line.startswith(PREFIX))
            if issue(state,original,row['metadata'])!=row:raise ValueError('central retry response differs')
        sys.stdout.buffer.write(raw)
    else:
        path,*rest=args;raw=Path(path).read_bytes()
        if op=='envelope':sys.stdout.buffer.write(envelope(state,raw,Path(rest[0]).read_bytes() if rest else None))
        elif op=='effective':sys.stdout.buffer.write(effective(state,raw))
        elif op=='original':sys.stdout.buffer.write(unpack(state,raw)[0])
        elif op=='waits':
            _,metadata=unpack(state,raw)
            for key,value in metadata.items():print(key+': '+value)
