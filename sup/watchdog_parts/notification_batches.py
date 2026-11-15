"""Import accumulated owned frames as bounded, restart-stable child sources."""
import json
from .notification_delivery import MAX_BYTES,read,save,sha
from .notification_source import MAGIC,decode_source


def import_owned(store,source,raw):
    rows=raw.split(b'\n')[:-1]
    if len(rows)<=256:return store.import_raw(source,raw)
    if (len(raw)>MAX_BYTES or not raw.endswith(b'\n') or
            any(not row.startswith(MAGIC.encode()) for row in rows)):
        raise ValueError('oversized/unframed notification source retained')
    # Validate the whole bounded owned source before publishing any child.
    # Legacy rows and derived views never acquire this partitioning authority.
    messages=decode_source(raw,limit=None)
    # Match import_raw's same-source coalescence even if an earlier child was
    # confirmed/archived before a crash allowed the next child to import.
    seen=set();unique=[]
    for row,message in zip(rows,messages):
        if message not in seen:unique.append(row);seen.add(message)
    batches=[b'\n'.join(unique[index:index+256])+b'\n' for index in range(0,len(unique),256)]
    if any(len(batch)>MAX_BYTES for batch in batches):raise ValueError('notification child batch oversized')
    manifest=dict(version=1,source=source,sha256=sha(raw),records=len(messages),unique_records=len(unique),batches=len(batches),algorithm='owned-frames-256-v1')
    path=store.root/'imports'/(source+'.batches')
    if path.exists() or path.is_symlink():
        prior=json.loads(read(path))
        if prior not in (dict(manifest,complete=False),dict(manifest,complete=True)):
            raise ValueError('notification batch manifest identity differs')
    else:save(path,dict(manifest,complete=False))
    for index,batch in enumerate(batches):
        child=sha((source+'\0'+manifest['sha256']+'\0'+str(index)).encode())
        store.import_raw(child,batch)
    # This small parent receipt never contains an unbounded event-ID array.
    # Child receipts retain their original <=256 identities and channel proofs.
    save(path,dict(manifest,complete=True))
