"""Small explicit behavior revisions over the immutable prep extraction proof."""
import base64
import copy
import difflib
import hashlib
import json
import os
import re
import stat
from contextlib import ExitStack
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def historical_bytes(root, name):
    path=Path(root)/name
    if path.is_symlink() or not path.is_file() or path.stat().st_size>512*1024:
        raise ValueError('invalid bounded prep history')
    raw=path.read_bytes()
    if name.endswith('.b64'):
        try:raw=base64.b64decode(raw.strip(),validate=True)
        except ValueError as error:raise ValueError('invalid encoded prep history') from error
    return raw


def revisions(root):
    path=Path(root)/'sup/prep/behavior-revisions.json'
    if not path.exists():return None
    row=json.loads(path.read_bytes())
    if row.get('version')!=1:raise ValueError('unknown prep behavior revision version')
    for name,key in [('sup/prep/extraction.json','base_certificate_sha256'),
                     ('sup/prep/wiring.diff','base_wiring_sha256')]:
        if digest((Path(root)/name).read_bytes())!=row[key]:
            raise ValueError('frozen prep proof changed: '+name)
    introduced=row.get('introduced_modules',[])
    if not isinstance(introduced,list):raise ValueError('invalid introduced prep modules')
    seen=set()
    for item in introduced:
        if (not isinstance(item,dict) or set(item)!={'path','sha256','reason'} or
                not isinstance(item['path'],str) or
                not re.fullmatch(r'sup/prep/[a-z][a-z0-9-]*\.sh',item['path']) or
                item['path'] in seen or not isinstance(item['reason'],str) or not item['reason'].strip() or
                not isinstance(item['sha256'],str) or not re.fullmatch('[0-9a-f]{64}',item['sha256'])):
            raise ValueError('invalid or duplicate introduced prep module')
        seen.add(item['path'])
    return row


def certificate(root):
    root=Path(root)
    record=json.loads((root/'sup/prep/extraction.json').read_bytes())
    revision=revisions(root)
    if revision is None:return record
    record=copy.deepcopy(record)
    for key in ('entry_sha256','closure_sha256'):record[key]=revision[key]
    rows={r['path']:r for r in record.get('behavior_revisions',[])}
    known={r['path'] for r in record['ranges']}
    seen=set()
    for row in revision['behavior_revisions']:
        if row['path'] not in known or row['path'] in seen or not row.get('reason'):
            raise ValueError('invalid or duplicate prep behavior revision')
        seen.add(row['path'])
        old=rows.get(row['path'])
        if old and any(row[key]!=old[key] for key in ('historical_path','historical_sha256')):
            raise ValueError('prep revision changed historical behavior proof')
        rows[row['path']]=row
    record['behavior_revisions']=list(rows.values())
    return record



def wiring_part(root, name):
    # No candidate path controls traversal: callers supply a canonical basename.
    # Open every source directory without following links, then bound allocation.
    with ExitStack() as cleanup:
        directory=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        cleanup.callback(os.close,directory)
        for component in ('sup','prep'):
            directory=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=directory)
            cleanup.callback(os.close,directory)
        descriptor=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(descriptor,'rb') as stream:
            metadata=os.fstat(stream.fileno())
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_size>256*1024:
                raise ValueError('invalid bounded prep wiring part')
            raw=stream.read(256*1024+1)
        if len(raw)>256*1024 or raw.count(b'\n')+bool(raw and not raw.endswith(b'\n'))>600:
            raise ValueError('oversized prep wiring part')
        return raw


def wiring_delta(root, revision):
    if 'wiring_delta_parts' not in revision:
        return (root/'sup/prep/behavior-wiring.diff').read_text()
    parts=revision['wiring_delta_parts']
    if not isinstance(parts,list) or not 2<=len(parts)<=8:
        raise ValueError('invalid prep wiring parts inventory')
    chunks=[]
    for index,part in enumerate(parts,1):
        name='behavior-wiring.diff' if index==1 else f'behavior-wiring-{index:02}.diff'
        if (not isinstance(part,dict) or set(part)!={'path','sha256'} or
                part['path']!='sup/prep/'+name or not isinstance(part['sha256'],str) or
                not re.fullmatch('[0-9a-f]{64}',part['sha256'])):
            raise ValueError('invalid canonical prep wiring part')
        raw=wiring_part(root,name)
        if digest(raw)!=part['sha256']:raise ValueError('prep wiring part hash mismatch')
        chunks.append(raw)
    return b''.join(chunks).decode('utf-8')


def verify_wiring(root,current):
    root=Path(root)
    frozen=(root/'sup/prep/wiring.diff').read_text()
    revision=revisions(root)
    if revision is None:
        if current!=frozen:raise ValueError('audited wiring diff mismatch')
        return
    delta=''.join(difflib.unified_diff(frozen.splitlines(True),current.splitlines(True),
                  fromfile='frozen prep wiring proof',tofile='current prep behavior wiring',n=0))
    expected=wiring_delta(root,revision)
    if (delta!=expected or digest(expected.encode())!=revision['wiring_delta_sha256'] or
            digest(current.encode())!=revision['current_wiring_sha256']):
        raise ValueError('audited prep behavior wiring mismatch')
