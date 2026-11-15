"""Stage-1 sources only: historical source shapes with synthetic repository bytes.

These excerpts were captured from task documentation on 2026-11-14. They do not
attest the complete v53 file, authorize scope, or simulate a successful proof.
No producer/phases/remedy/proof implementation is imported by this fixture.
"""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from scope_production import contract as c, provenance
from agreement_producer_parts.source_routes import KEY, record
import agreement_sources

BASE = 'a'*40
SHAPES = [
    dict(slice_id='LR125-C2', expected_files=['docs/architecture/VERIFIER_CONSOLIDATION.md'],
         objective='Each obligation of the candidate verifier (verify-mobile-auth-otp-api-client-endpoint-source-runtime-contract-gate.mjs) is owned by a named surviving check, proven by a detector-bound before/after mutation.',
         expected_files_open=['surviving verifier tests that gain the mutations']),
    dict(slice_id='V14-LAYTIMING', expected_files=[],
         objective='the project lay/reveal timing verifier admits the sealed v1.4 OWN-8 reveal timing (6/5/4 s) and rejects v1.3/unknown versions, as packeted in c6558982821 (refresh on current main)',
         expected_files_open=['scripts/verify-*lay-timing*.mjs', 'scripts/verify-*lay-timing*.test.mjs']),
    dict(slice_id='V14-MOBILE0039', expected_files=[],
         objective='re-derive the lost a715356d MOBILE-0039 repair from source (root cause, not a patch) so the C-PUR0 verification lane is green',
         expected_files_open=['(two files per #1527 c6615889262; re-derive)'])]
TARGETS = {'LR125-C2':[['scripts/surviving-verifier.test.mjs']],
           'V14-LAYTIMING':[['scripts/verify-project-lay-timing.mjs'], ['scripts/verify-project-lay-timing.test.mjs']],
           'V14-MOBILE0039':[['apps/mobile/client.ts', 'apps/mobile/client.test.ts']]}


class Provider:
    def __init__(self, root):
        self.state=Path(root)/'state';self.state.mkdir()
        self.tasks=Path(root)/'selected-tasks';self.tasks.mkdir()
        self.inputs={KEY:json.dumps(dict(tasks=str(self.tasks))).encode()}
        self.owner=None
        record(self,self.tasks,{})
        self.files={'docs/source.md':b'Exact implementation and detector-bound tests.\n',
                    'docs/architecture/VERIFIER_CONSOLIDATION.md':b'Existing survivor map.\n'}
        self.modes={}
        self.remote={
            'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6558982821':b'Timing fixture context, not Owner authority.',
            'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6615889262':b'Two-file fixture context, not an approved packet.'}

    def git(self,*args):
        if args==('ls-tree','-rz','--full-tree',BASE):
            value=''.join(self.modes.get(path,'100644')+' blob '+hashlib.sha1(
                b'blob '+str(len(raw)).encode()+b'\0'+raw).hexdigest()+'\t'+path+'\0'
                for path,raw in sorted(self.files.items()))
        elif len(args)==2 and args[0]=='show' and args[1].startswith(BASE+':'):
            value=self.files[args[1][41:]].decode()
        else:raise AssertionError('unbound Git source: '+repr(args))
        self.inputs['git:'+json.dumps(args)]=json.dumps(dict(returncode=0,stdout=value,stderr='')).encode()
        return SimpleNamespace(returncode=0,stdout=value,stderr='')

    def file(self,path):
        raw=Path(path).read_bytes();self.inputs[str(path)]=raw;return raw

    def read(self,url):
        if url not in self.remote:raise ValueError('required fixture reference missing')
        raw=self.remote[url];self.inputs[url]=raw;return raw

    def task_document(self,source,digest):
        raw=agreement_sources.read_regular(self.tasks,agreement_sources.tasks_path(source))
        self.inputs['task-source:'+source]=raw
        return agreement_sources.verified(raw,digest)


def example(provider,shape=0):
    row=dict(copy.deepcopy(SHAPES[shape]),kind='PR',status='TODO')
    plan=dict(_source_sha256='b'*64,slices=[row])
    paths=TARGETS[row['slice_id']]
    coverage=[dict(index=i,entry=entry,paths=paths[i],reason='Implementation and detector coverage',
                   citations=[dict(path='docs/source.md',sha256=c.sha(provider.files['docs/source.md']),quote='detector-bound tests')])
              for i,entry in enumerate(c.open_entries(row))]
    exact=sorted(set(row['expected_files'])|{path for group in paths for path in group})
    from scope_production.source_context import digest
    payload=dict(source_context_sha256=digest(plan,row),kind='SCOPE_MEASUREMENT',version=1,slice_id=row['slice_id'],objective=row['objective'],
                 source_sha256=plan['_source_sha256'],base=BASE,open_entries=c.open_entries(row),
                 original_expected_files=row['expected_files'],expected_files=exact,coverage=coverage,
                 new_paths=sorted(path for path in exact if path not in provider.files),owner_scope=None,
                 primary_sources=provenance.descriptors(provenance.snapshot(row,provider,BASE)),
                 author=dict(agent='supervisor',instance='assembly-fixture'),
                 measurement_agent=dict(agent='Codex',model='fixture-model',instance='measurement-fixture'))
    return plan,row,payload
