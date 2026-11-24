#!/bin/bash
# Direct landed invocations must acquire the same runtime mounts as services.
case "$(readlink -f "${BASH_SOURCE[0]}")" in
  */generations/*/baloot-autopilot3/*)
    [ "${BASH_SOURCE[0]}" != "$0" ] || exec python3 -B "$(dirname "$(readlink -f "$0")")/landed_entry.py" "$0" "$@" ;;
esac
# Lesson 173: the ONLY way to append a standing lesson. Appends the next numbered lesson and triggers ap3-sync at once,
# so khalidWorks and sknana never differ on rules/standing-lessons.md (a hand append after a sync raised a CRIT hash mismatch).
# Usage: sup/add-lesson.sh "<lesson text without number>"
# Metadata JSON is an index, or {"index": ..., "core": ..., "routing": ...}.
# Metadata-only update: sup/add-lesson.sh --update-index <json> <author> <reviewer>
# LIBRARY_ADMISSION: fixed CLI and lock | Bash@5 | positional checks, flock fd 9 |
# Bash Reference positional parameters/conditional (2026-11-24) | sup/add-lesson.sh
set -euo pipefail
if [ -n "${AP3_LANDED_GENERATION:-}" ]; then
  echo 'REFUSE: lessons are qualified source; update a candidate and land the reviewed generation with sup/land.sh' >&2
  exit 1
fi
D=/home/khalid/work/baloot-autopilot3; F=$D/rules/standing-lessons.md
if [ "${1:-}" = --recover-pending ]; then
  if [ $# -ne 1 ]; then
    echo 'usage: add-lesson.sh --recover-pending' >&2
    exit 2
  fi
  exec 9> "$F.lock"
  if ! flock -w 30 9; then
    echo "lesson append busy; nothing changed" >&2
    exit 1
  fi
  PYTHONPATH="$D/sup" python3 -B -m lessons.recovery "$D/rules" /home/khalid/work/codex-tasks/sknana-cmd
  exit
fi
operation=append; metadata=; author=; reviewer=; txt=${1:?lesson text}
if [ "$txt" = --update-index ]; then
  [ $# -eq 4 ] || { echo 'usage: add-lesson.sh --update-index <json> <author> <reviewer>' >&2; exit 2; }
  operation=update; metadata=$2; author=$3; reviewer=$4; txt=
else
# Lesson 247: a numeric-only text or a second argument means the caller passed "<n> <text>" (lessons 212-246 were saved as their own numbers); refuse.
[ $# -eq 1 ] || { echo "usage: add-lesson.sh \"<text>\" (exactly one argument; the number is assigned automatically)" >&2; exit 2; }
[[ "$txt" =~ ^[0-9[:space:]]+$ || ${#txt} -lt 40 ]] && { echo "lesson text too short or numeric-only; refusing" >&2; exit 2; }
fi
# This stable lock survives atomic publication. Allocation, validation, append
# and command publication are one transaction for every supported writer.
exec 9> "$F.lock"; flock -w 30 9 || { echo "lesson append busy; nothing changed" >&2; exit 1; }
n=$(grep -oE '^[0-9]+\.' "$F" | tr -d . | sort -n | tail -1); n=$((n + 1))
# The durable journal precedes both publications. A retry completes the same
# transaction; a failed queue rename never destroys its synchronization intent.
python3 - "$D" "$F" "$txt" /home/khalid/work/codex-tasks/sknana-cmd "$n" "$operation" "$metadata" "$author" "$reviewer" <<'PY_LESSON'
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
operation, metadata, author, reviewer = sys.argv[6:]
pending=source.parent/'.standing-lessons.pending'
index_path=source.parent/'standing-lessons.index.json'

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

sys.path.insert(0,str(root/'sup'))
from lesson_inventory import inventory as lesson_inventory, encoded_lesson
from lesson_index import (appended_index, load_json, validate_generation, validate_index_update,
                          metadata_review_hash, FILES, MAX_METADATA_BYTES)

def validate(text, index, auxiliary=None):
    validate_generation(text, index, *(auxiliary if auxiliary is not None else
                                      [load_json(source.parent/name) for name in FILES[1:]]))

def candidate():
    value=load_json(metadata)
    if isinstance(value,dict) and set(value)=={'index','core','routing'}:
        return value['index'],[value['core'],value['routing']]
    return value,None

def validate_update(old,new,old_aux,new_aux,author,reviewer):
    validate_index_update(old,new,author,reviewer)
    for before,after,key in zip(old_aux,new_aux,('rules','routes')):
        if before['schema_version']>after['schema_version']:
            raise ValueError('lesson metadata schema downgrade refused')
        previous={item['id']:item for item in before[key]}
        for item in after[key]:
            if item!=previous.get(item['id']):
                review=item['review']
                if review['author']!=author or review['reviewer']!=reviewer:
                    raise ValueError('core/route review must match writer identities')
                if key=='rules' and review['source_sha256']!=metadata_review_hash(item,{row['id']:row for row in new['lessons']}):
                    raise ValueError('changed core requires current source-bound review')

def inventory(data):return lesson_inventory(data)[-1][0]

def identity(record):
    payload={k:v for k,v in record.items() if k!='id'}
    return hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()

def finish(record):
    from lessons.recovery import INSTALLER_INTENT, JournalRefusal, recover_pending_locked
    try:
        result = recover_pending_locked(source.parent, queue)
    except JournalRefusal as error:
        print('REFUSE: ' + str(error), file=sys.stderr)
        sys.exit(1)
    if result is INSTALLER_INTENT:
        print('REFUSE: invalid lesson transaction; retain intent and reconcile', file=sys.stderr)
        sys.exit(1)
    op = record.get('operation', 'append')
    print('lesson ' + str(record['number']) + ' ' +
          ('added' if op == 'append' else 'metadata updated') + '; ap3-sync queued')

if pending.is_symlink():raise ValueError('symlinked lesson transaction')
if pending.exists():
    record=load_json(pending);finish(record)
    if operation=='append' and record.get('operation','append')=='append' and record['text']==text:sys.exit(0)
    if (operation=='update' and record.get('operation')=='update' and
        record['index_after']==candidate()[0] and record.get('aux_after')==candidate()[1] and
        record['author']==author and record['reviewer']==reviewer):sys.exit(0)
    allocated=inventory(source.read_text())+1

before=source.read_text();number=inventory(before)+(operation=='append')
if operation=='append' and number!=allocated:raise ValueError('lesson allocation changed during transaction; retry')
old_index=load_json(index_path);validate(before,old_index)
# Explicit continuation encoding: unindented numbered body instructions must
# never enter any reader's top-level lesson inventory, even if their number grows.
stamp=datetime.now(timezone.utc).strftime('%Y-%m-%d')
after=(before+'\n'+str(number)+'. '+encoded_lesson(text)+' ('+stamp+')\n' if operation=='append' else before)
if inventory(after)!=number:raise ValueError('resulting lesson inventory invalid')
new_index,new_aux=(appended_index(before,old_index,after),None) if operation=='append' else candidate()
validate(after,new_index,new_aux)
old_aux=[load_json(source.parent/name) for name in FILES[1:]]
if operation=='update':validate_update(old_index,new_index,old_aux,new_aux if new_aux is not None else old_aux,author,reviewer)
candidate_aux=new_aux if new_aux is not None else old_aux
for position,(name,value) in enumerate(zip(FILES,(new_index,*candidate_aux))):
    path=source.parent/name
    publishing=(value!=old_index if position==0 else (new_aux is not None and value!=old_aux[position-1]))
    size=(len((json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
          if publishing else path.stat().st_size)
    if size>MAX_METADATA_BYTES:
        raise ValueError(f'{name} exceeds metadata size cap of {MAX_METADATA_BYTES} bytes')
record=dict(version=3,text=text,number=number,before=before,after=after,
            mode=source.stat().st_mode & 0o777,date=stamp,operation=operation,
            index_before=old_index,index_after=new_index,index_mode=index_path.stat().st_mode & 0o777,
            author=author,reviewer=reviewer)
if new_aux is not None:
    record.update(version=4,aux_before=old_aux,aux_after=new_aux,
                  aux_modes=[(source.parent/name).stat().st_mode & 0o777 for name in FILES[1:]])
record['id']=identity(record)
publish(pending,json.dumps(record,sort_keys=True))
finish(record)
PY_LESSON
