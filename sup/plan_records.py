"""v53 completion TSV and hash-bound JSON evidence primitives."""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re

COLUMNS=['row_id','slice_id','kind','attempt','supersedes','utc_date','outcome','evidence_url','evidence_sha256','who']
KINDS={'CHECK','OWNER','LOCAL-GATE-EXCEPTION','LOCAL-GATE-DISPOSITION','MINI-REPLAN-APPROVED','PR'}
OUTCOMES={'PASS','FAIL','DISPOSITIONED','DEFERRED','NOT_NEEDED'}
HEX40=re.compile(r'[0-9a-f]{40}')
HEX64=re.compile(r'[0-9a-f]{64}')


def sha(raw):return hashlib.sha256(raw).hexdigest()


def utc(text):
    value=datetime.fromisoformat(text.replace('Z','+00:00'))
    if value.tzinfo is None or value.utcoffset().total_seconds()!=0:raise ValueError('not UTC')
    return value.timestamp()


class ParsedRecords(list):
    """Keep exact TSV source for identity revalidation, including rejected columns."""
    def __init__(self, rows, source):
        super().__init__(rows)
        self.source=source
        self.source_digest=sha(source.encode())
        self.parsed_digest=sha(json.dumps(rows,sort_keys=True).encode())


def revalidate_records(rows, ids):
    """Only reparse original source; an invalid source never becomes repaired TSV."""
    if isinstance(rows,ParsedRecords):
        if (not isinstance(rows.source,str) or sha(rows.source.encode())!=rows.source_digest or
                sha(json.dumps(rows,sort_keys=True).encode())!=rows.parsed_digest):
            raise ValueError('parsed completion records changed before identity revalidation')
        return read_records(rows.source,ids)
    # Explicit in-memory fixture records have no original TSV. Keep every known
    # invalidity conservatively; a caller must supply parsed source to discharge
    # an unknown identity after an overlay materializes it.
    text=io.StringIO();writer=csv.writer(text,delimiter='\t',lineterminator='\n')
    writer.writerows([[row.get(key,'') for key in COLUMNS] for row in rows])
    parsed=list(read_records(text.getvalue(),ids))
    if len(parsed)!=len(rows):raise ValueError('completion fixture rows cannot be revalidated losslessly')
    for old,new in zip(rows,parsed):
        if old.get('invalid'):
            new['invalid']=old['invalid'];new['sid']=old.get('sid',old.get('slice_id','?'))
    bad={row['sid'] for row in parsed if row['invalid']}
    for row in parsed:
        if row['sid'] in bad:row['invalid']=row['invalid'] or 'another malformed attempt for this slice'
    return parsed


def malformed_sid(tail,ids):
    """Recover only two terminated CSV fields; never repair the rejected row."""
    state='start';fields=0
    for index,char in enumerate(tail):
        if state=='quoted':
            if char=='"':state='closed'
            continue
        if state=='closed' and char=='"':state='quoted';continue
        if char=='\t':
            fields+=1
            if fields==2:
                prefix=next(csv.reader(io.StringIO(tail[:index],newline=''),delimiter='\t',strict=True))
                return prefix[1] if prefix[1] in ids else '?'
            state='start';continue
        if char in '\r\n' or state=='closed':break
        state='quoted' if state=='start' and char=='"' else 'plain'
    # Preserve the existing conservative association for an incomplete prefix.
    # A proven CSV prefix above always wins over tabs inside a quoted row_id.
    candidate=tail.splitlines()[0].split('\t') if tail else []
    return candidate[1] if len(candidate)>1 and candidate[1] in ids else '?'


def read_records(text,ids):
    rows=[];seen=set();latest={}
    source_lines=io.StringIO(text,newline='').readlines()
    parsed=csv.reader(io.StringIO(text,newline=''),delimiter='\t',strict=True)
    def records():
        while True:
            start=parsed.line_num
            try:yield next(parsed)
            except StopIteration:return
            except csv.Error as error:
                # strict csv may consume a quoted malformed tail. Recover only
                # its identifier, never treat any of its fields as authority.
                tail=''.join(source_lines[start:])
                sid=malformed_sid(tail,ids)
                rows.append(dict(sid=sid,line=parsed.line_num,invalid='malformed TSV: '+str(error)))
                return
    for line,cols in enumerate(records(),1):
        if not cols or cols[0].startswith('#') or cols==COLUMNS:continue
        sid=cols[1] if len(cols)>1 else '?'
        row=dict(zip(COLUMNS,cols));problem=None
        try:
            if len(cols)!=10 or not all(cols):raise ValueError('expected ten nonempty columns')
            if sid not in ids:raise ValueError('unknown slice_id')
            if row['row_id'] in seen:raise ValueError('duplicate row_id')
            if row['kind'] not in KINDS or row['outcome'] not in OUTCOMES:raise ValueError('unknown kind/outcome')
            previous=latest.get(sid);attempt=int(row['attempt'])
            if str(attempt)!=row['attempt'] or attempt!=(int(previous['attempt'])+1 if previous else 1):
                raise ValueError('attempt out of file order or skipped')
            if row['supersedes']!=(previous['row_id'] if previous else '-'):
                raise ValueError('supersedes must be immediately prior attempt')
            utc(row['utc_date'])
            if not HEX64.fullmatch(row['evidence_sha256']):raise ValueError('evidence sha256 required')
            latest[sid]=row
        except (ValueError,KeyError) as e:problem=str(e)
        if row.get('row_id'):seen.add(row['row_id'])
        rows.append(dict(row,sid=sid,line=line,invalid=problem))
    # A malformed identifiable later row invalidates the whole slice, including an earlier PASS.
    from collections import Counter
    counts=Counter(r.get('row_id') for r in rows if r.get('row_id'))
    for r in rows:
        if counts.get(r.get('row_id'),0)>1:r['invalid']='duplicate row_id'
    bad={r['sid'] for r in rows if r['invalid']}
    for r in rows:
        if r['sid'] in bad:r['invalid']=r['invalid'] or 'another malformed attempt for this slice'
    return ParsedRecords(rows,text)


def artifact(row,read):
    raw=read(row['evidence_url'])
    if sha(raw)!=row['evidence_sha256']:raise ValueError('evidence digest mismatch')
    value=json.loads(raw)
    if not isinstance(value,dict):raise ValueError('artifact is not an object')
    return value


def independent(review, author, sid, digest, head=None, objective=None, different_model=False):
    if not isinstance(review,dict) or not isinstance(author,dict):return False
    person=review.get('reviewer',{})
    if not isinstance(person,dict):return False
    return (all(person.get(k) for k in ('agent','model','instance')) and author.get('instance') and
            person['agent'] in {'Claude','Codex'} and author.get('agent') in {'Claude','Codex','supervisor'} and
            person['agent']!=author['agent'] and
            person['instance']!=author['instance'] and (not different_model or person['model']!=author.get('model')) and
            review.get('outcome')=='PASS' and review.get('slice_id')==sid and review.get('sha256')==digest and
            (head is None or review.get('head')==head) and (objective is None or review.get('objective')==objective))
