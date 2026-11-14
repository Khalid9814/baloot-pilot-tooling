"""Small explicit behavior revisions over the immutable prep extraction proof."""
import copy
import difflib
import hashlib
import json
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def revisions(root):
    path=Path(root)/'sup/prep/behavior-revisions.json'
    if not path.exists():return None
    row=json.loads(path.read_bytes())
    if row.get('version')!=1:raise ValueError('unknown prep behavior revision version')
    for name,key in [('sup/prep/extraction.json','base_certificate_sha256'),
                     ('sup/prep/wiring.diff','base_wiring_sha256')]:
        if digest((Path(root)/name).read_bytes())!=row[key]:
            raise ValueError('frozen prep proof changed: '+name)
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


def verify_wiring(root,current):
    root=Path(root)
    frozen=(root/'sup/prep/wiring.diff').read_text()
    revision=revisions(root)
    if revision is None:
        if current!=frozen:raise ValueError('audited wiring diff mismatch')
        return
    delta=''.join(difflib.unified_diff(frozen.splitlines(True),current.splitlines(True),
                  fromfile='frozen prep wiring proof',tofile='current prep behavior wiring',n=0))
    expected=(root/'sup/prep/behavior-wiring.diff').read_text()
    if (delta!=expected or digest(expected.encode())!=revision['wiring_delta_sha256'] or
            digest(current.encode())!=revision['current_wiring_sha256']):
        raise ValueError('audited prep behavior wiring mismatch')
