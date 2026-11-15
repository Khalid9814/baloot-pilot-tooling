"""Static byte reconstruction of the S2 extraction; does not execute the pilot."""
import hashlib
import json
from pathlib import Path
import subprocess
from .baloot_source import read_baloot


def verify(root):
    root = Path(root)
    read_baloot(root/'baloot.sh')
    certificate = json.loads((root/'sup/baloot/extraction.json').read_bytes())
    for field, name in [('entry_sha256','baloot.sh'), ('closure_sha256','sup/baloot/closure.json')]:
        if hashlib.sha256((root/name).read_bytes()).hexdigest() != certificate[field]:
            raise ValueError('unreviewed extraction wiring: ' + name)
    revisions = {}
    if 'behavior_revision' in certificate:
        revision = certificate['behavior_revision']
        raw = (root/revision['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest() != revision['sha256']:
            raise ValueError('unreviewed baloot behavior revision')
        revisions = json.loads(raw)['files']
    used = set()
    chunks = [(r['start'],r['end'],bytes.fromhex(r['hex'])) for r in certificate['retained']]
    for row in certificate['ranges']:
        raw = (root/row['path']).read_bytes()
        if row['path'] in revisions:
            change = revisions[row['path']]; used.add(row['path'])
            if (change['original_sha256'] != row['sha256'] or
                    hashlib.sha256(raw).hexdigest() != change['sha256']):
                raise ValueError('baloot behavior revision identity differs')
            for edit in reversed(change['replacements']):
                before,after = edit['before'].encode(),edit['after'].encode()
                if not before or not after or raw.count(after) != 1:
                    raise ValueError('baloot revision is not uniquely reversible')
                raw = raw.replace(after,before)
        if hashlib.sha256(raw).hexdigest() != row['sha256']:
            raise ValueError('changed extracted bytes: ' + row['path'])
        for old,new in reversed(certificate['wiring'].get(row['path'],[])):
            if new.encode() not in raw:
                raise ValueError('missing wiring: ' + row['path'])
            raw = raw.replace(new.encode(),old.encode())
        chunks.append((row['parent_start'],row['parent_end'],raw))
    if used != set(revisions):raise ValueError('unused baloot behavior revision')
    parent = b''
    for start,end,raw in sorted(chunks):
        if start != len(parent) or len(raw) != end-start:
            raise ValueError('non-bijective extraction')
        parent += raw
    if hashlib.sha256(parent).hexdigest() != certificate['parent_sha256']:
        raise ValueError('parent SHA-256 differs')
    blob = hashlib.sha1(b'blob '+str(len(parent)).encode()+b'\0'+parent).hexdigest()
    if blob != certificate['parent_blob']:
        raise ValueError('parent Git blob differs')
    if (root/'.git').exists():
        actual = subprocess.check_output(['git','-C',str(root),'cat-file','blob',blob])
        if actual != parent:
            raise ValueError('parent Git bytes differ')
    # Retained notification consumer must still see the original actual body.
    start = parent.index(b'tg() {'); end = parent.index(b'\n}\n',start)+3
    if parent[start:end] not in (root/'baloot.sh').read_bytes():
        raise ValueError('notification compatibility body changed')
    for path in [root/'baloot.sh', *sorted((root/'sup/baloot').glob('*.sh'))]:
        subprocess.run(['bash','-n',str(path)],check=True)
    return dict(reconstruction='PASS', modules=len(certificate['ranges']), parent_blob=blob)
