"""Closed current revisions over the untouched S2 byte certificate."""
import hashlib
import json
import re
from pathlib import Path

ENTRY_HISTORY = 'sup/baloot/history/entry-before-pr83-split-claim.sh.txt'
CLOSURE_HISTORY = 'sup/baloot/history/closure-before-pr83-split-claim.json'
REVIEW_MEMBERS = ('sup/baloot/active-slot.sh', 'sup/baloot/repair.sh',
                  'sup/baloot/review-runtime.sh', 'threads.sh')
FIELDS = {'schema', 'reason', 'base_certificate_sha256', 'historical_entry_sha256',
          'historical_closure_sha256', 'current_entry_sha256', 'current_closure_sha256',
          'external_revision'}


def digest(raw):return hashlib.sha256(raw).hexdigest()


def verify_current_wiring(root, certificate):
    root=Path(root);path=root/'sup/baloot/current-wiring.json'
    entry=(root/'baloot.sh').read_bytes();closure=(root/'sup/baloot/closure.json').read_bytes()
    if not path.exists() and not path.is_symlink():
        for raw,key in ((entry,'entry_sha256'),(closure,'closure_sha256')):
            if digest(raw)!=certificate[key]:raise ValueError('unreviewed extraction wiring: '+key)
        return
    raw=path.read_bytes()
    if len(raw)>16384:raise ValueError('oversized baloot wiring revision')
    row=json.loads(raw)
    if (not isinstance(row,dict) or set(row) not in (FIELDS,FIELDS|{'review_boundary'}) or row['schema']!='baloot-current-wiring/v1' or
            not isinstance(row['reason'],str) or not row['reason'].strip()):
        raise ValueError('invalid baloot wiring revision schema')
    for key in FIELDS-{'schema','reason','external_revision'}:
        if not isinstance(row[key],str) or not re.fullmatch('[0-9a-f]{64}',row[key]):
            raise ValueError('invalid baloot wiring revision digest')
    if digest((root/'sup/baloot/extraction.json').read_bytes())!=row['base_certificate_sha256']:
        raise ValueError('original baloot certificate changed')
    original_entry=(root/ENTRY_HISTORY).read_bytes();original_closure=(root/CLOSURE_HISTORY).read_bytes()
    for raw,key,old_key in ((original_entry,'historical_entry_sha256','entry_sha256'),
                            (original_closure,'historical_closure_sha256','closure_sha256')):
        if digest(raw)!=row[key] or row[key]!=certificate[old_key]:
            raise ValueError('original baloot wiring history changed')
    if digest(entry)!=row['current_entry_sha256'] or digest(closure)!=row['current_closure_sha256']:
        raise ValueError('current baloot wiring pin differs')
    oldpin=certificate['closure_sha256'].encode();newpin=row['current_closure_sha256'].encode()
    if (original_entry.count(oldpin)!=1 or
            original_entry.count(b"hexdigest() != '"+oldpin+b"'")!=1 or
            entry!=original_entry.replace(oldpin,newpin,1)):
        raise ValueError('baloot entry changed beyond the unique closure pin')
    revision=row['external_revision']
    if (not isinstance(revision,dict) or set(revision)!={'path','before_sha256','after_sha256'} or
            revision['path']!='gate-summary.sh'):
        raise ValueError('only the declared external gate revision is supported')
    before=json.loads(original_closure);after=json.loads(closure)
    if (revision['before_sha256']!=before['files']['gate-summary.sh'] or
            revision['after_sha256']!=digest((root/'gate-summary.sh').read_bytes()) or
            revision['before_sha256']==revision['after_sha256']):
        raise ValueError('external gate revision identity differs')
    before['files']['gate-summary.sh']=revision['after_sha256']
    projection={}
    if 'review_boundary' in row:
        boundary=row['review_boundary']
        if (not isinstance(boundary,dict) or set(boundary)!={'schema','reason','members'} or
                boundary['schema']!='baloot-review-boundary/v1' or
                not isinstance(boundary['reason'],str) or not boundary['reason'].strip() or
                not isinstance(boundary['members'],dict) or set(boundary['members'])!=set(REVIEW_MEMBERS)):
            raise ValueError('invalid baloot review boundary schema')
        for name in REVIEW_MEMBERS:
            member=boundary['members'][name]
            if (not isinstance(member,dict) or set(member)!={'historical_sha256','current_sha256'} or
                    any(not isinstance(v,str) or not re.fullmatch('[0-9a-f]{64}',v) for v in member.values())):
                raise ValueError('invalid baloot review boundary digest')
            history=root/'sup/baloot/history'/('before-review-boundary-'+Path(name).name+'.txt')
            if history.is_symlink() or not history.is_file() or history.stat().st_size>262144:
                raise ValueError('invalid baloot review boundary history')
            historical=history.read_bytes()
            if (digest(historical)!=member['historical_sha256'] or
                    member['historical_sha256']!=before['files'][name]):
                raise ValueError('baloot review boundary history differs from original closure')
            if digest((root/name).read_bytes())!=member['current_sha256']:
                raise ValueError('baloot closure changed beyond the external gate revision: review member')
            before['files'][name]=member['current_sha256']
            if name.startswith('sup/baloot/'):
                if name not in {r['path'] for r in certificate['ranges']}:
                    raise ValueError('review projection is not an extracted stage')
                projection[name]=historical
    if after!=before:raise ValueError('baloot closure changed beyond the external gate revision')
    return projection
