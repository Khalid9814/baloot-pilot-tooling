#!/bin/bash
# Lesson 173: the ONLY way to append a standing lesson. Appends the next numbered lesson and triggers ap3-sync at once,
# so khalidWorks and sknana never differ on rules/standing-lessons.md (a hand append after a sync raised a CRIT hash mismatch).
# Usage: sup/add-lesson.sh "<lesson text without number>"
set -euo pipefail
D=/home/khalid/work/baloot-autopilot3; F=$D/rules/standing-lessons.md; txt=${1:?lesson text}
# Lesson 247: a numeric-only text or a second argument means the caller passed "<n> <text>" (lessons 212-246 were saved as their own numbers); refuse.
[ $# -eq 1 ] || { echo "usage: add-lesson.sh \"<text>\" (exactly one argument; the number is assigned automatically)" >&2; exit 2; }
[[ "$txt" =~ ^[0-9[:space:]]+$ || ${#txt} -lt 40 ]] && { echo "lesson text too short or numeric-only; refusing" >&2; exit 2; }
# This stable lock survives atomic publication. Allocation, validation, append
# and command publication are one transaction for every supported writer.
exec 9> "$F.lock"; flock -w 30 9 || { echo "lesson append busy; nothing changed" >&2; exit 1; }
n=$(grep -oE '^[0-9]+\.' "$F" | tr -d . | sort -n | tail -1); n=$((n + 1))
# The durable journal precedes both publications. A retry completes the same
# transaction; a failed queue rename never destroys its synchronization intent.
python3 - "$D" "$F" "$txt" /home/khalid/work/codex-tasks/sknana-cmd "$n" <<'PY_LESSON'
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from datetime import date, datetime, timezone

root, source, text, queue = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4])
allocated=int(sys.argv[5])
pending=source.parent/'.standing-lessons.pending'

def sync(directory):
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY)
    try:os.fsync(fd)
    finally:os.close(fd)

def publish(path,data,mode=0o600):
    fd,tmp=tempfile.mkstemp(prefix='.lesson-',dir=path.parent)
    try:
        with os.fdopen(fd,'w') as stream:
            stream.write(data);stream.flush();os.fchmod(stream.fileno(),mode);os.fsync(stream.fileno())
        os.replace(tmp,path);sync(path.parent)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def inventory(data):
    top=0
    for match in re.finditer(r'^([0-9]+)\.',data,re.M):
        number=int(match[1])
        if number<=top:raise ValueError('lesson inventory has duplicate/out-of-order numbers')
        top=number
    return top

def encoded_lesson(text):
    if not isinstance(text,str) or len(text)<40 or not any(c.isalpha() for c in text):
        raise ValueError('lesson text too short or without a textual body; refusing')
    return re.sub(r'(?m)^([0-9]+\.)',r'    \1',text)

def identity(record):
    payload={k:v for k,v in record.items() if k!='id'}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def finish(record):
    if (not isinstance(record,dict) or record.get('version')!=2 or
        set(record)!={'version','id','text','number','before','after','mode','date'} or
        not isinstance(record.get('before'),str) or
        not isinstance(record.get('after'),str) or not isinstance(record.get('text'),str) or
        record.get('id')!=identity(record)):
        raise ValueError('invalid lesson transaction; retain intent and reconcile')
    before=record['before'];number=record['number'];mode=record['mode']
    if (type(number) is not int or not inventory(before) or number!=inventory(before)+1 or
        type(mode) is not int or mode not in (0o600,0o640,0o644,0o660,0o664) or
        mode!=source.stat().st_mode & 0o777):
        raise ValueError('invalid lesson number/mode; retain intent and reconcile')
    stamp=record['date']
    if not isinstance(stamp,str) or date.fromisoformat(stamp).isoformat()!=stamp:
        raise ValueError('invalid lesson date')
    expected=before+'\n'+str(number)+'. '+encoded_lesson(record['text'])+' ('+stamp+')\n'
    if record['after']!=expected or inventory(expected)!=number:
        raise ValueError('lesson transaction is not the exact append-only transformation')
    current=source.read_text()
    if current not in (record['before'],record['after']):
        raise ValueError('lesson changed outside pending transaction; retain intent and reconcile')
    if current!=record['after']:publish(source,record['after'],record['mode'])
    # Keep the established outbox name so interrupted pre-upgrade publications
    # cannot be duplicated by a retry under the stronger journal format.
    text_hash=hashlib.sha256(record['text'].encode()).hexdigest()
    target=queue/('lesson-'+text_hash+'-'+str(record['number'])+'.cmd')
    # Existing matching commands are already published; do not enqueue twice.
    if target.is_symlink():raise ValueError('symlinked sync destination')
    if not target.is_file() or target.read_text()!='ap3-sync\n':publish(target,'ap3-sync\n')
    pending.unlink();sync(pending.parent)
    print('lesson '+str(record['number'])+' added; ap3-sync queued')

if pending.is_symlink():raise ValueError('symlinked lesson transaction')
if pending.exists():
    record=json.loads(pending.read_text());finish(record)
    if record['text']==text:sys.exit(0)
    allocated=inventory(source.read_text())+1

before=source.read_text();number=inventory(before)+1
if number!=allocated:raise ValueError('lesson allocation changed during transaction; retry')
# Explicit continuation encoding: unindented numbered body instructions must
# never enter any reader's top-level lesson inventory, even if their number grows.
encoded=encoded_lesson(text)
stamp=datetime.now(timezone.utc).strftime('%Y-%m-%d')
after=before+'\n'+str(number)+'. '+encoded+' ('+stamp+')\n'
if inventory(after)!=number:raise ValueError('resulting lesson inventory invalid')
record=dict(version=2,text=text,number=number,before=before,after=after,
            mode=source.stat().st_mode & 0o777,date=stamp)
record['id']=identity(record)
publish(pending,json.dumps(record,sort_keys=True))
finish(record)
PY_LESSON
