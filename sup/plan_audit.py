"""Hash-bound LR130 audit artifacts, snapshot replay and full-DAG release binding.

Artifacts/receipts are JSON (even when saved with .md). FINAL_AUDIT_LR130.md
appends `AUDIT_BINDING: <JSON>` records. Nothing here executes an audit or asserts
that a human/agent review happened; the independently written receipts are inputs.
"""
# Direct landed CLI invocations re-attest before executing a writer.
if __name__ == '__main__':
    from pathlib import Path as _AP3Path
    if any(p.name == 'generations' for p in _AP3Path(__file__).resolve().parents):
        import sys as _ap3_sys
        _ap3_sys.path.insert(0, str(_AP3Path(__file__).resolve().parent))
        from landed_entry import fence as _ap3_fence
        _ap3_fence(__file__)
import argparse
import ast
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from plan_records import sha,HEX40,independent
from plan_evidence import Provider

MAX_AUDIT_ARTIFACT_BYTES=2*1024*1024
MAX_AUDIT_TRANSCRIPT_BYTES=16*1024*1024


def audit_bytes(path,limit):
    """Capture one stable regular audit-tree leaf without following symlinks."""
    path=Path(path);directory=os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open(path.name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=directory)
        with os.fdopen(fd,'rb') as source:
            before=os.fstat(source.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size>limit:raise ValueError('bounded audit input refused')
            raw=source.read(limit+1);after=os.fstat(source.fileno())
            fields=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
            if len(raw)>limit or len(raw)!=before.st_size or fields(before)!=fields(after):raise ValueError('bounded audit input refused')
            return raw
    except (OSError,ValueError) as error:
        if str(error)=='bounded audit input refused':raise
        raise ValueError('bounded audit input refused') from error
    finally:os.close(directory)

def runtime_code(directory,read=None,available=None):
    """Derive the package/import closure from the supplied historical source."""
    directory=Path(directory)
    read=read or (lambda name:code_bytes(directory,name))
    if available is None:
        available=set()
        def failed(error):raise error
        for parent,dirs,files in os.walk(directory,onerror=failed,followlinks=False):
            dirs[:]=[n for n in dirs if not (Path(parent)/n).is_symlink()]
            available.update((Path(parent)/n).relative_to(directory).as_posix() for n in files)
    available=set(available)
    pending=['plan_audit.py','plan_receipt.py','owner-ledger-chain.py','ledger-approval-check.sh']
    names=set()
    def module(name):
        if not name:return
        path=name.replace('.','/')
        parts=path.split('/')
        for count in range(1,len(parts)):
            prefix='/'.join(parts[:count])
            if prefix+'/__init__.py' in available:pending.append(prefix+'/__init__.py')
            elif prefix+'.py' in available:
                pending.append(prefix+'.py');return
        options=(path+'/__init__.py',path+'.py')
        found=next((p for p in options if p in available),None)
        if found:
            pending.append(found)
            parts=PurePosixPath(found).parts[:-1]
            for count in range(1,len(parts)+1):
                init='/'.join(parts[:count])+'/__init__.py'
                if init in available:pending.append(init)
    while pending:
        name=pending.pop()
        if name in names:continue
        if not code_name(name) or name not in available:raise ValueError('missing historical replay module: '+name)
        names.add(name)
        if not name.endswith('.py'):continue
        tree=ast.parse(read(name),filename=name)
        package=list(PurePosixPath(name).parts[:-1])
        for node in ast.walk(tree):
            if isinstance(node,ast.Constant) and isinstance(node.value,str):
                # Preserve flat historical sibling-script discovery. New package
                # siblings and explicit relative script paths use the same Git
                # inventory; never resolve a literal against live host files.
                value=node.value
                if value.endswith(('.py','.sh')):
                    for local in (PurePosixPath(value).name,value,
                                  (PurePosixPath(*package)/value).as_posix()):
                        if code_name(local) and local in available:pending.append(local)
            if isinstance(node,ast.Import):
                for item in node.names:module(item.name)
            elif isinstance(node,ast.ImportFrom):
                parts=[]
                if node.level:
                    if node.level>len(package):raise ValueError('escaping relative replay import')
                    parts=package[:len(package)-node.level+1]
                if node.module:parts+=node.module.split('.')
                target='.'.join(parts);module(target)
                for item in node.names:
                    if item.name!='*':module('.'.join([*parts,item.name]))
    return sorted(names)


def code_name(name):
    return (isinstance(name,str) and bool(name) and '\\' not in name and '\x00' not in name
            and not PurePosixPath(name).is_absolute() and name==PurePosixPath(name).as_posix()
            and all(part not in ('','.','..') for part in name.split('/')))


def code_root(directory):
    """Open every ancestor without following links, including artifact roots."""
    path=Path(os.path.abspath(directory));fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for part in path.parts[1:]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=child
        return fd
    except BaseException:
        os.close(fd);raise


def code_bytes(directory,name):
    if not code_name(name):raise ValueError('noncanonical replay member')
    fd=code_root(directory)
    try:
        parts=PurePosixPath(name).parts
        for part in parts[:-1]:
            child=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=child
        child=os.open(parts[-1],os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(child,'rb') as source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):raise ValueError('nonregular replay member')
            return source.read()
    finally:os.close(fd)


def code_layout(directory,names):
    """Only declared regular files and their required package directories exist."""
    if not all(code_name(name) for name in names):return False
    expected_dirs={p.as_posix() for name in names for p in PurePosixPath(name).parents if p.as_posix()!='.'}
    files=set();directories=set()
    def walk(fd,prefix=''):
        with os.scandir(fd) as entries:
            for entry in entries:
                name=prefix+entry.name;mode=entry.stat(follow_symlinks=False).st_mode
                if not code_name(name):raise ValueError('noncanonical replay member')
                if stat.S_ISDIR(mode):
                    directories.add(name)
                    child=os.open(entry.name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
                    try:walk(child,name+'/')
                    finally:os.close(child)
                elif stat.S_ISREG(mode):files.add(name)
                else:raise ValueError('nonregular replay member')
    fd=code_root(directory)
    try:walk(fd)
    finally:os.close(fd)
    return files==set(names) and directories==expected_dirs


CODE=runtime_code(Path(__file__).resolve().parent)
AUDIT_ID=re.compile(r'LR130-(?:AUDIT|REAUDIT)(?:-[2-3])?')


def expected_identity(plan):
    audits=[s for s in plan['slices'] if AUDIT_ID.fullmatch(s['slice_id'])]
    if not audits:raise ValueError('approved audit identity missing')
    return max(audits,key=lambda s:s['order'])['slice_id']



class Snapshots:
    def __init__(self,root,manifest):
        self.root=Path(root);self.items={};self.used=set()
        for r in manifest:
            source=r['source'];path=Path(r['file'])
            if source in self.items or path.is_absolute() or '..' in path.parts:raise ValueError('duplicate/escaping snapshot')
            p=self.root/path
            if p.is_symlink() or not p.resolve().is_relative_to(self.root.resolve()) or not p.is_file():raise ValueError('missing/symlinked snapshot')
            raw=p.read_bytes()
            if sha(raw)!=r['sha256']:raise ValueError('snapshot hash mismatch')
            self.items[source]=raw
    def read(self,source):
        if source not in self.items:raise ValueError('input missing from snapshots: '+source)
        self.used.add(source);return self.items[source]


class Replay(Provider):
    def __init__(self,snapshots,context):
        self.snapshots=snapshots
        plan=json.loads(snapshots.read('plan'))
        merged=json.loads(snapshots.read('merged'))
        opened=json.loads(snapshots.read('open'))
        super().__init__(plan,context['state'],context['repo'],merged,opened)
        from agreement_producer_parts.source_routes import KEY, restore
        if KEY in snapshots.items: restore(self, snapshots.read(KEY))
    def surface_fact(self,key):
        return json.loads(self.snapshots.read(key))
    def task_document(self,source,digest):
        from agreement_sources import verified,tasks_path
        tasks_path(source)
        raw=self.snapshots.read('task-source:'+source)
        self.inputs['task-source:'+source]=raw
        return verified(raw,digest)
    def agreement_directory(self):
        return Path(self.snapshots.read('agreement-root').decode())
    def agreement_inventory(self,path):
        return json.loads(self.snapshots.read('agreement-inventory:'+str(path)))
    def amendment_proposals(self):
        if 'amendment-inventory' not in self.snapshots.items:return []
        return [json.loads(self.file(p)) for p in json.loads(self.snapshots.read('amendment-inventory'))]
    def exclusion_policy(self):
        from light_gate_policy import parse_exclusions
        if self.snapshots.read('exclusions-valid')!=b'1':return None
        return parse_exclusions(self.file(self.state/'no-light-gate-codes'))
    def review_file(self,path):
        path=Path(path)
        if path.name in {'system.md','standing-lessons.md','review_publishers.py'}:
            return self.snapshots.read('review-policy:'+path.name)
        return self.file(path,missing=b'')
    def file(self,path,missing=None):
        raw=self.snapshots.read(str(path));self.inputs[str(path)]=raw;return raw
    def api(self,path,pages=False,fresh=False):
        key='github:'+path+(':pages' if pages else '')
        data=json.loads(self.snapshots.read(key))
        return [r for p in data for r in p] if pages else data
    def git(self,*args):
        data=json.loads(self.snapshots.read('git:'+json.dumps(args)))
        return subprocess.CompletedProcess(args,data['returncode'],data['stdout'],data['stderr'])
    def split_proposals(self):
        from scope_production.partitions import selected
        return selected(self,[json.loads(self.file(p)) for p in json.loads(self.snapshots.read('split-inventory'))])
    def scope_proposals(self):
        from plan_scope_resolution import scope_records
        return scope_records([Path(p) for p in json.loads(self.snapshots.read('scope-inventory'))],self.file)
    def review_packet_inventory(self):
        return [Path(p) for p in json.loads(self.snapshots.read('review-packet-inventory'))]
    def queue_inventory(self):
        return [Path(p) for p in json.loads(self.snapshots.read('queue-inventory'))]
    def historical_ci_green(self,pr,record,code):
        key='checks:'+pr['head']['sha'];self.inputs[key]=self.snapshots.read(key)
        return super().historical_ci_green(pr,record,code)
    def ci_green(self,head):
        from merge_slot import required_green
        rules=self.api('rules/branches/main')
        names=[x for r in rules if r.get('type')=='required_status_checks' for x in r['parameters']['required_status_checks']]
        numbers={p['number'] for p in [*self.merged,*self.open_prs,*getattr(self,'known_prs',{}).values()] if (p.get('head',{}).get('sha') or p.get('headRefOid'))==head}
        if len(numbers)!=1:raise ValueError('CI evidence has no unique PR identity')
        return required_green(self.snapshots.read('checks:'+head).decode(),names,state=self.state,head=head,pr=numbers.pop(),read=lambda path:self.file(path,missing=b''))


def snapshot_engine(root,a,expected_audit=None,release=False):
    from plan_completion import Completion,identity_ids
    from plan_records import read_records
    from plan_overlays import apply as apply_overlays
    snapshots=Snapshots(root,a['inputs']);p=Replay(snapshots,a['context'])
    if p.git('rev-parse','origin/main').stdout.strip()!=a['audited_sha']:raise ValueError('snapshots from another audited main')
    rows=read_records(snapshots.read('completions').decode(),identity_ids(p.plan,p))
    p.plan=apply_overlays(p.plan,rows,p)
    sid=a.get('slice_id','')
    expected=expected_audit or (expected_identity(p.plan) if release else sid)
    if not AUDIT_ID.fullmatch(sid) or sid not in {s['slice_id'] for s in p.plan['slices']} or sid!=expected:
        raise ValueError('audit identity differs from expected audit/re-audit')
    rows=read_records(snapshots.read('completions').decode(),identity_ids(p.plan,p))
    engine=Completion(p.plan,rows,p)
    scope=engine.audit_scope(sid)
    if not scope:raise ValueError('audit mechanical scope is empty')
    return snapshots,engine,scope


def mechanical(root,a):
    snapshots,engine,scope=snapshot_engine(root,a)
    value={sid:engine.done(sid) for sid in scope}
    output=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    if set(a.get('consumed_inputs',[]))-snapshots.items.keys():raise ValueError('originally consumed input omitted')
    return output


def code_valid(root,a):
    try:
        entries=a['code'];names={r['file'] for r in entries}
        if len(entries)!=len(names) or not HEX40.fullmatch(a.get('pilot_commit','')):return False
        code=Path(root)/'code'
        # Reject unmanifested imports before consulting the pinned tooling tree.
        if not code_layout(code,names):return False
        # Discover the closure from the audit-time Git tree, never today's imports.
        def git(*args):
            return subprocess.run(['git','--git-dir=/home/khalid/work/ap3-tooling.git',*args],capture_output=True)
        inventory=git('ls-tree','-rz',a['pilot_commit']+':sup')
        if inventory.returncode:return False
        available=set();committed={}
        for record in filter(None,inventory.stdout.split(b'\0')):
            metadata,name=record.split(b'\t',1);mode,kind,_=metadata.split()
            if mode in (b'100644',b'100755') and kind==b'blob':available.add(name.decode())
        def read(name):
            if name not in available or not code_name(name):raise ValueError('invalid historical replay member')
            if name not in committed:
                result=git('show',a['pilot_commit']+':sup/'+name)
                if result.returncode:raise ValueError('missing historical replay module')
                committed[name]=result.stdout
            return committed[name]
        if names!=set(runtime_code('.',read,available)):return False
        for row in entries:
            if sha(code_bytes(code,row['file']))!=row['sha256']:return False
            if sha(read(row['file']))!=row['sha256']:return False
        return True
    except (OSError,ValueError,KeyError,TypeError,SyntaxError):return False


def verify_artifact(a,receipt,root,scope,resolve,code_check=code_valid,recompute=None,artifact_digest=None,trusted_plan_sha256=None,expected_audit=None):
    if (a.get('command')!='audit-run' or not re.fullmatch(r'[A-Za-z0-9_-]+',a.get('run_id','')) or
        not HEX40.fullmatch(a.get('audited_sha','')) or a.get('scope')!=scope or a.get('outcome')!='CLEAN'):
        raise ValueError('audit command/run/SHA/scope/outcome mismatch')
    auditor=a.get('auditor',{})
    if not all(auditor.get(k) for k in ('agent','model','instance')):raise ValueError('auditor identity missing')
    transcript=Path(root)/'transcript.log'
    try:transcript_raw=audit_bytes(transcript,MAX_AUDIT_TRANSCRIPT_BYTES)
    except ValueError as error:raise ValueError('missing/changed run transcript: '+str(error)) from error
    if sha(transcript_raw)!=a.get('transcript_sha256'):raise ValueError('missing/changed run transcript')
    nonmechanical=[s for s in scope if not s.startswith('MECHANICAL:')]
    entries=a.get('entries',[]);checks=receipt.get('rechecks',[])
    if [e.get('scope') for e in entries]!=nonmechanical or [e.get('scope') for e in checks]!=nonmechanical:
        raise ValueError('every non-mechanical scope entry must be independently rechecked')
    for entry in entries+checks:
        if entry.get('outcome')!='PASS' or not entry.get('citations') or not entry.get('method'):
            raise ValueError('missing scope evidence/recheck method')
        if not all(resolve(c,a['audited_sha']) for c in entry['citations']):raise ValueError('unresolvable scope citation')
    digest=artifact_digest or sha(json.dumps(a,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())
    if not independent(receipt,auditor,a['slice_id'],digest,a['audited_sha'],different_model=True):raise ValueError('receipt is not an independent different-model review of this artifact')
    if receipt.get('scope')!=scope or receipt.get('transcript_sha256')!=a['transcript_sha256']:
        raise ValueError('unrelated audit receipt')
    if not code_check(root,a):raise ValueError('snapshot code differs from exact pilot commit')
    from plan_receipt import APPROVED
    saved=Snapshots(root,a['inputs'])
    if sha(saved.read('plan'))!=(trusted_plan_sha256 or APPROVED):raise ValueError('snapshot plan differs from owner-approved source')
    _,_,mechanical_keys=snapshot_engine(root,a,expected_audit,release=True)
    if recompute is None:
        # Execute only bytes just matched to the immutable tooling commit. Replay
        # provider serves saved inputs and never falls back to live GitHub/files.
        try:retained_raw=audit_bytes(Path(root)/'artifact.json',MAX_AUDIT_ARTIFACT_BYTES);retained=json.loads(retained_raw)
        except (ValueError,UnicodeDecodeError,RecursionError) as error:raise ValueError('bounded audit input refused') from error
        if retained!=a:raise ValueError('replay artifact changed')
        with tempfile.TemporaryDirectory(prefix='pilot-audit-replay-') as tmp:
            code=Path(tmp)
            names=[row['file'] for row in a['code']]
            if len(names)!=len(set(names)) or not code_layout(Path(root)/'code',names):
                raise ValueError('unmanifested replay module')
            for row in a['code']:
                raw=code_bytes(Path(root)/'code',row['file'])
                if sha(raw)!=row['sha256']:raise ValueError('snapshot code changed before replay')
                target=code/row['file'];target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(raw)
            # -I ignores inherited PYTHONPATH/user-site; -S disables site hooks.
            # Only the closed verified directory and trusted stdlib are searched.
            wrapper='import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); runpy.run_module("plan_audit",run_name="__main__")'
            result=subprocess.run([sys.executable,'-I','-S','-B','-c',wrapper,str(code),
                                   '--replay',str(Path(root).resolve())],capture_output=True,timeout=600,cwd=tmp)
        if result.returncode:raise ValueError('snapshot completion replay failed')
        computed=result.stdout.rstrip(b'\n')
    else:computed=recompute(root,a)
    m=a.get('mechanical',{})
    if not isinstance(m.get('output'),str) or sha(m['output'].encode())!=m.get('sha256') or computed!=m['output'].encode():
        raise ValueError('embedded mechanical output differs from snapshot recomputation')
    values=json.loads(computed)
    if not isinstance(values,dict) or set(values)!=set(mechanical_keys) or any(type(v) is not bool for v in values.values()):
        raise ValueError('mechanical scope key set or result types differ')
    if receipt.get('mechanical_sha256')!=m['sha256'] or not all(values.values()):
        raise ValueError('mechanical scope not complete or reviewer recomputation differs')
    return True


def binding(provider,release,report,a,receipt,root,scope,**kwargs):
    audited=a['audited_sha'];run=a['run_id']
    if not HEX40.fullmatch(release) or provider.git('merge-base','--is-ancestor',audited,release).returncode:
        raise ValueError('audited SHA is not an ancestor of release')
    if report.get('audited_sha')!=audited or report.get('outcome')!='CLEAN' or not report.get('artifact') or not report.get('receipt'):
        raise ValueError('release report does not bind the exact CLEAN audit and receipt')
    if sha(provider.read(report['artifact']['url']))!=report['artifact']['sha256'] or sha(provider.read(report['receipt']['url']))!=report['receipt']['sha256']:
        raise ValueError('report artifact/receipt hash mismatch')
    if json.loads(provider.read(report['artifact']['url']))!=a or json.loads(provider.read(report['receipt']['url']))!=receipt:
        raise ValueError('report refers to a different artifact/receipt')
    verify_artifact(a,receipt,root,scope,provider.resolve_citation,artifact_digest=report['artifact']['sha256'],**kwargs)
    commits=provider.git('rev-list',audited+'..'+release)
    if commits.returncode:raise ValueError('release history unreadable')
    for commit in commits.stdout.splitlines():
        parents=provider.git('rev-list','--parents','-n','1',commit)
        if parents.returncode or len(parents.stdout.split())<2:raise ValueError('commit parents unavailable')
        first=parents.stdout.split()[1]
        diff=provider.git('diff','--no-ext-diff','--no-textconv','--name-only',first,commit)
        if diff.returncode:raise ValueError('release diff unavailable')
        for path in diff.stdout.splitlines():
            if path not in ('docs/release/FINAL_AUDIT_LR130.md','docs/release/RELEASE_GO_PACKET.md') and not path.startswith('docs/release-evidence/'+run+'/'):
                raise ValueError('intervening commit touched another path: '+path)
        old=provider.git('show',first+':docs/release/FINAL_AUDIT_LR130.md')
        new=provider.git('show',commit+':docs/release/FINAL_AUDIT_LR130.md')
        if old.returncode==0 and (new.returncode or not new.stdout.startswith(old.stdout)):
            raise ValueError('a later commit edited the earlier audit report')
    # Tools committed for the release must be byte-for-byte the audit snapshot.
    for row in a['code']:
        r=provider.git('show',release+':docs/release-evidence/'+run+'/tools/'+row['file'])
        if r.returncode or sha(r.stdout.encode())!=row['sha256']:raise ValueError('release tool snapshot mismatch')
    return True


def main():
    p=argparse.ArgumentParser();p.add_argument('--replay',type=Path,required=True);args=p.parse_args()
    try:
        raw=audit_bytes(args.replay/'artifact.json',MAX_AUDIT_ARTIFACT_BYTES)
        a=json.loads(raw)
        if not isinstance(a,dict):raise ValueError('bounded audit input refused')
        print(mechanical(args.replay,a).decode());return 0
    except (OSError,ValueError,KeyError,TypeError,UnicodeDecodeError,RecursionError) as e:
        if isinstance(e,(OSError,UnicodeDecodeError,RecursionError)) or str(e)=='bounded audit input refused':
            e=ValueError('bounded audit input refused')
        print(str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
