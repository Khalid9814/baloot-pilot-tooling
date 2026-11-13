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
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from plan_records import sha,HEX40,independent
from plan_evidence import Provider

def runtime_code(directory,read=None,available=None):
    """Derive local imports, including lazy imports, from the verified roots."""
    directory=Path(directory)
    read=read or (lambda name:(directory/name).read_bytes())
    available=set(available) if available is not None else {p.name for p in directory.iterdir() if p.is_file()}
    pending=['plan_audit.py','plan_receipt.py','owner-ledger-chain.py','ledger-approval-check.sh']
    names=set()
    while pending:
        name=pending.pop()
        if name in names:continue
        names.add(name)
        if not name.endswith('.py'):continue
        tree=ast.parse(read(name),filename=name)
        for node in ast.walk(tree):
            if isinstance(node,ast.Constant) and isinstance(node.value,str):
                local=Path(node.value).name
                if local.endswith(('.py','.sh')) and local in available:pending.append(local)
            modules=([node.module] if isinstance(node,ast.ImportFrom) else
                     [n.name for n in node.names] if isinstance(node,ast.Import) else [])
            for module in modules:
                if not module:continue
                local=module.split('.')[0]+'.py'
                if local in available:pending.append(local)
    return sorted(names)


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
        return [json.loads(self.file(p)) for p in json.loads(self.snapshots.read('split-inventory'))]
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
    entries=a['code'];names={r['file'] for r in entries}
    if len(entries)!=len(names) or not HEX40.fullmatch(a.get('pilot_commit','')):return False
    if any(not isinstance(n,str) or Path(n).name!=n or n in ('.','..') for n in names):return False
    code=Path(root)/'code'
    # Reject unmanifested imports before consulting the pinned tooling tree.
    if code.is_symlink() or {p.name for p in code.iterdir()}!=names:return False
    # Discover the closure from the audit-time Git tree, never today's imports.
    def git(*args):
        return subprocess.run(['git','--git-dir=/home/khalid/work/ap3-tooling.git',*args],capture_output=True)
    inventory=git('ls-tree','-r','--name-only',a['pilot_commit']+':sup')
    if inventory.returncode:return False
    available=set(inventory.stdout.decode().splitlines());committed={}
    def read(name):
        if name not in committed:
            result=git('show',a['pilot_commit']+':sup/'+name)
            if result.returncode:raise ValueError('missing historical replay module')
            committed[name]=result.stdout
        return committed[name]
    if names!=set(runtime_code('.',read,available)):return False
    # Reject unmanifested source, bytecode, packages and import hooks. The replay
    # also copies verified bytes into a private directory to close import races.
    for row in entries:
        path=Path(root)/'code'/row['file']
        if path.is_symlink() or sha(path.read_bytes())!=row['sha256']:return False
        if sha(read(row['file']))!=row['sha256']:return False
    return True


def verify_artifact(a,receipt,root,scope,resolve,code_check=code_valid,recompute=None,artifact_digest=None,trusted_plan_sha256=None,expected_audit=None):
    if (a.get('command')!='audit-run' or not re.fullmatch(r'[A-Za-z0-9_-]+',a.get('run_id','')) or
        not HEX40.fullmatch(a.get('audited_sha','')) or a.get('scope')!=scope or a.get('outcome')!='CLEAN'):
        raise ValueError('audit command/run/SHA/scope/outcome mismatch')
    auditor=a.get('auditor',{})
    if not all(auditor.get(k) for k in ('agent','model','instance')):raise ValueError('auditor identity missing')
    transcript=Path(root)/'transcript.log'
    if transcript.is_symlink() or sha(transcript.read_bytes())!=a.get('transcript_sha256'):raise ValueError('missing/changed run transcript')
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
        if json.loads((Path(root)/'artifact.json').read_text())!=a:raise ValueError('replay artifact changed')
        with tempfile.TemporaryDirectory(prefix='pilot-audit-replay-') as tmp:
            code=Path(tmp)
            for row in a['code']:
                if Path(row['file']).name!=row['file']:raise ValueError('unmanifested replay module')
                raw=(Path(root)/'code'/row['file']).read_bytes()
                if sha(raw)!=row['sha256']:raise ValueError('snapshot code changed before replay')
                (code/row['file']).write_bytes(raw)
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
        a=json.loads((args.replay/'artifact.json').read_text());print(mechanical(args.replay,a).decode());return 0
    except (OSError,ValueError,KeyError,TypeError) as e:
        print(str(e),file=sys.stderr);return 1


if __name__=='__main__':sys.exit(main())
