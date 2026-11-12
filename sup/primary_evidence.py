"""Primary repair evidence is nonempty and producer-bound to exact run/head."""
import json,re,sys
from pathlib import Path
from plan_records import sha
from pr_lifecycle import load,save

def seal(path,pr,head,run):
    path=Path(path);raw=path.read_bytes()
    if not raw.strip() or not re.fullmatch('[0-9a-f]{40}',head) or not run or path.is_symlink():raise ValueError('nonempty producer-bound evidence required')
    save(Path(str(path)+'.identity.json'),dict(version=1,pr=int(pr),head=head,run=str(run),sha256=sha(raw)))

def verify(path,pr,head):
    path=Path(path);raw=path.read_bytes();record=json.loads(Path(str(path)+'.identity.json').read_text())
    if path.is_symlink() or not raw.strip() or record.get('version')!=1 or record.get('pr')!=int(pr) or record.get('head')!=head or not record.get('run') or record.get('sha256')!=sha(raw):raise ValueError('primary evidence missing/stale/unbound')
    return True

def collection(path,pr,head,op,reason=''):
    """One evidence-only attempt per head/repair epoch; never touch round counts."""
    state=Path(path).parent
    if not re.fullmatch('[0-9a-f]{40}',head):raise ValueError('invalid collection head')
    epoch=load(state,int(pr))['epoch']
    dest=state/f'primary-evidence-collection-{int(pr)}.json'
    if dest.is_symlink():raise ValueError('symlink collection record')
    row=json.loads(dest.read_text()) if dest.exists() else {}
    same=row.get('head')==head and row.get('epoch')==epoch
    if op=='begin':
        if same:raise ValueError(row.get('reason') or 'previous collection interrupted before producing fresh evidence')
        row=dict(head=head,epoch=epoch,status='collecting',reason='')
    elif op=='fail':
        if same and row.get('status')=='failed':return False
        row=dict(head=head,epoch=epoch,status='failed',reason=reason)
    elif op=='done':
        if not same:raise ValueError('collection identity changed')
        row.update(status='complete',reason='collection already completed for this head/epoch; evidence invalidated again')
    else:raise ValueError('unknown collection operation')
    save(dest,row)
    return True

if __name__=='__main__':
    try:
        op,path,pr,head,*run=sys.argv[1:]
        if op in ('begin','fail','done'):
            if not collection(path,int(pr),head,op,run[0] if run else ''):sys.exit(2)
        else:seal(path,int(pr),head,run[0]) if op=='seal' else verify(path,int(pr),head)
    except (OSError,ValueError,KeyError,IndexError) as exc:print(str(exc),file=sys.stderr);sys.exit(1)
