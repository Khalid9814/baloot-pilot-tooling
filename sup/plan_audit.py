"""Hash-bound LR130 audit artifacts, snapshot replay and full-DAG release binding.

Artifacts/receipts are JSON (even when saved with .md). FINAL_AUDIT_LR130.md
appends `AUDIT_BINDING: <JSON>` records. Nothing here executes an audit or asserts
that a human/agent review happened; the independently written receipts are inputs.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from plan_records import sha,HEX40,independent
from plan_evidence import Provider

CODE=['plan_records.py','plan_owner.py','plan_heavy.py','plan_pr.py','plan_completion.py','plan_evidence.py',
      'plan_audit.py','plan_overlays.py','plan_audit_orders.py','merge_enforcement.py','merge_slot.py','owner_requests.py','owner-ledger-chain.py','ledger-approval-check.sh']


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
    def file(self,path,missing=None):
        raw=self.snapshots.read(str(path));self.inputs[str(path)]=raw;return raw
    def api(self,path,pages=False):
        key='github:'+path+(':pages' if pages else '')
        data=json.loads(self.snapshots.read(key))
        return [r for p in data for r in p] if pages else data
    def git(self,*args):
        data=json.loads(self.snapshots.read('git:'+json.dumps(args)))
        return subprocess.CompletedProcess(args,data['returncode'],data['stdout'],data['stderr'])
    def split_proposals(self):
        return [json.loads(self.file(p)) for p in json.loads(self.snapshots.read('split-inventory'))]
    def queue_inventory(self):
        return [Path(p) for p in json.loads(self.snapshots.read('queue-inventory'))]
    def ci_green(self,head):
        from merge_slot import required_green
        rules=self.api('rules/branches/main')
        names={x['context'] for r in rules if r.get('type')=='required_status_checks' for x in r['parameters']['required_status_checks']}
        return required_green(self.snapshots.read('checks:'+head).decode(),names)


def mechanical(root,a):
    from plan_completion import Completion
    from plan_records import read_records
    snapshots=Snapshots(root,a['inputs']);p=Replay(snapshots,a['context'])
    if p.git('rev-parse','origin/main').stdout.strip()!=a['audited_sha']:raise ValueError('snapshots from another audited main')
    rows=read_records(snapshots.read('completions').decode(),{s['slice_id'] for s in p.plan['slices']})
    from plan_overlays import apply as apply_overlays
    p.plan=apply_overlays(p.plan,rows,p)
    rows=read_records(snapshots.read('completions').decode(),{s['slice_id'] for s in p.plan['slices']})
    engine=Completion(p.plan,rows,p)
    scope=engine.audit_scope(a['slice_id'])
    value={sid:engine.done(sid) for sid in scope}
    output=json.dumps(value,sort_keys=True,separators=(',',':')).encode()
    if set(a.get('consumed_inputs',[]))-snapshots.items.keys():raise ValueError('originally consumed input omitted')
    return output


def code_valid(root,a):
    entries=a['code'];names={r['file'] for r in entries}
    if names!=set(CODE) or len(entries)!=len(CODE) or not HEX40.fullmatch(a.get('pilot_commit','')):return False
    code=Path(root)/'code'
    # Reject unmanifested source, bytecode, packages and import hooks. The replay
    # also copies verified bytes into a private directory to close import races.
    if code.is_symlink() or {p.name for p in code.iterdir()}!=set(CODE):return False
    for row in entries:
        path=Path(root)/'code'/row['file']
        if path.is_symlink() or sha(path.read_bytes())!=row['sha256']:return False
        result=subprocess.run(['git','--git-dir=/home/khalid/work/ap3-tooling.git','show',a['pilot_commit']+':sup/'+row['file']],capture_output=True)
        if result.returncode or sha(result.stdout)!=row['sha256']:return False
    return True


def verify_artifact(a,receipt,root,scope,resolve,code_check=code_valid,recompute=None,artifact_digest=None,trusted_plan_sha256=None):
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
    if recompute is None:
        # Execute only bytes just matched to the immutable tooling commit. Replay
        # provider serves saved inputs and never falls back to live GitHub/files.
        if json.loads((Path(root)/'artifact.json').read_text())!=a:raise ValueError('replay artifact changed')
        with tempfile.TemporaryDirectory(prefix='pilot-audit-replay-') as tmp:
            code=Path(tmp)
            for row in a['code']:
                if row['file'] not in CODE:raise ValueError('unmanifested replay module')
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
    if receipt.get('mechanical_sha256')!=m['sha256'] or not all(json.loads(computed).values()):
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
