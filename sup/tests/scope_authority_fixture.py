"""Hosted canonical generated scope -> chooser -> inputs -> consumer -> replay."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from sup.tests import test_issue02_effective_inputs as effective_fixture
from agreement_producer_parts.input_context import bind
from agreement_producer_parts.task_context import VerifiedPrimary,verified_row
from plan_completion import Completion
from plan_evidence import Provider
from plan_overlays import load_effective
from plan_records import read_records
from plan_audit import Replay
import agreement_sources as sources
import agreement_producer as consumer
from scope_production import contract
from scope_production.producer import produce


class AuthorityFixture(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        self.e=effective_fixture.EffectiveInputs();self.e.setUp();self.addCleanup(self.e.doCleanups)
        self.f=self.e.f;self.state=self.e.state;self.f.base='a'*40
        self.bases={self.f.base}
        self.f.row.update(status='TODO',title='Source census')
        self.f.plan['execution_policy']['completion_records']=True
        self.f.save_plan()
        self.e.child.update(status='TODO',expected_files_open=['the detector test'],title='Generated repair')
        self.e.seal()
        self.f.files.update({'docs/original.md':'Original scope proof.\n',
                             'docs/source.md':'Workload cause requires an implementation detector test.\n'})
        def git(provider,*args):
            if args==('rev-parse','origin/main^{commit}'):out=self.f.base+'\n'
            elif len(args)==4 and args[:3]==('ls-tree','-rz','--full-tree') and args[3] in self.bases:
                out=''.join('100644 blob '+hashlib.sha1(b'blob '+str(len(text.encode())).encode()+b'\0'+text.encode()).hexdigest()+'\t'+path+'\0'
                            for path,text in sorted(self.f.files.items()))
            elif len(args)==2 and args[0]=='show' and args[1][:40] in self.bases and args[1][40:41]==':':
                out=self.f.files[args[1][41:]]
            else:raise AssertionError('unbound Git fixture '+repr(args))
            value=dict(returncode=0,stdout=out,stderr='')
            provider.inputs['git:'+json.dumps(args)]=json.dumps(value).encode()
            return SimpleNamespace(**value)
        p=patch.object(Provider,'git',git);p.start();self.addCleanup(p.stop)
        def read(provider,url):
            raw=self.e.artifacts[url];number=int(url.rsplit('-',1)[1])
            provider.inputs['github:issues/comments/'+str(number)]=json.dumps(dict(id=number,body=raw.decode(),html_url=url,
                issue_url='https://api.github.com/repos/Khalid9814/baloot-platform/issues/1527',
                user=dict(login='fixture'),updated_at='2026-11-12T00:00:00Z')).encode()
            return raw
        reader=patch.object(Provider,'read',read);reader.start();self.addCleanup(reader.stop)
        self.calls=[]

    def context(self):
        return dict(plan=self.f.root/sources.V53_FILE,completions=self.f.root/'plan-completions.tsv')

    def plan(self):
        return load_effective(self.f.root/sources.V53_FILE,self.state,self.f.root,self.f.root/'plan-completions.tsv',context=self.context())

    def provider(self,plan):
        return bind(Provider(plan,self.state,self.f.root,merged=[],open_prs=[]),self.f.root,context=self.context())

    def engine(self,plan,p):
        text=p.file(self.f.root/'plan-completions.tsv',missing=b'').decode()
        return Completion(plan,read_records(text,{s['slice_id'] for s in plan['slices']}),p)

    def model(self,agent,stage,request):
        self.calls.append(stage)
        if stage=='discover':answer=dict(inspect=['docs/source.md'])
        elif stage=='measure':
            answer=dict(expected_files=['apps/api/trace.spec.ts','docs/original.md'],new_paths=['apps/api/trace.spec.ts'],
                coverage=[dict(index=0,entry=request['open_entries'][0],paths=['apps/api/trace.spec.ts'],reason='Detector-bound source requirement',
                    citations=[dict(path='docs/source.md',sha256=contract.sha(self.f.files['docs/source.md'].encode()),quote='implementation detector test')])])
        else:answer=dict(outcome='PASS',findings=[],reason='Reviewed complete source and coverage')
        return dict(identity=dict(agent=agent,model='fixture-'+agent,instance=stage+'-'+str(len(self.calls))),answer=answer)

    def measure(self,sid='CHILD'):
        plan=self.plan();p=self.provider(plan);row=next(s for s in plan['slices'] if s['slice_id']==sid)
        from sup.tests.scope_transaction_fixture import FixtureEffects
        from agreement_producer_parts.task_context import measurement_source
        row,_,_,_=measurement_source(p,sid,self.f.base)
        produce(plan,row,p,self.f.base,FixtureEffects(p,self.model))
        return self.plan()

    def primary(self,p,sid):
        def read(source,digest=None):
            if source.startswith('tasks:'):return p.task_document(source,digest)
            if source.startswith('ledger:'):return p.owner.block(source)
            if source.startswith('https://github.com/'):return p.read(source).decode()
            if source.startswith('repo:'):return p.git('show',self.f.base+':'+source[5:]).stdout
            return sources.primary_special(source,digest)
        return VerifiedPrimary(read,p,sid,self.f.base)

    def build(self,plan,sid='CHILD'):
        self.e.generate(sid=sid)
        manifest=json.loads((self.f.root/'agreement-inputs'/(sid+'.json')).read_bytes())
        row=next(s for s in plan['slices'] if s['slice_id']==sid);p=self.provider(plan)
        built=consumer.build_inputs(row,manifest,self.f.base,p.owner.block,self.primary(p,sid))
        return row,p,manifest,built

    def replay(self,p):
        saved=dict(p.inputs,plan=self.f.raw,merged=b'[]',open=b'[]')
        snapshots=SimpleNamespace(items=saved,read=lambda key:saved[key])
        replay=Replay(snapshots,dict(state=str(self.state),repo=str(self.f.root)))
        from plan_evidence_parts.sources import SourcesMethods
        import plan_evidence
        replay.read=lambda url:SourcesMethods.read(replay,url,_module_context=vars(plan_evidence))
        return replay,saved
