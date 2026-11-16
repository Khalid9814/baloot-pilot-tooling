"""Synthetic sealed proof setup; actual copied-store/Git consumption is separate.

No production Owner authority, physical qualification or model call is supplied.
The synthetic Git adapter is used only while constructing synthetic proof bytes;
the consumer receives the real Provider and unchanged Scope verification code.
"""
from contextlib import contextmanager
from pathlib import Path
import shutil
import subprocess
import tempfile
from unittest.mock import patch
from health_parts import merge_probe_transport as transport,merge_probe_io as boundary
from health_parts.merge_probe_snapshot import inventory
from plan_evidence import Provider
from scope_production import git_reads
from sup.tests import scope_contract_fixture as sources,scope_proof_records_fixture as proofs
from sup.tests.scope_git_test_support import synthetic

SUP=Path(__file__).resolve().parents[1]


class CapturedScope:
    def __init__(self,root):
        self.root=Path(root);original=self.root/'original';original.mkdir()
        self.source=sources.Provider(original)
        self.workspace=self.root/'private';self.workspace.mkdir()
        for name in ('home','tmp'):(self.workspace/name).mkdir()
        self.repo=self.workspace/'repo';self.tools=self.workspace/'tools'
        self.env=transport.environment(self.workspace,{})
        self.git('init','--quiet','--template=',str(self.repo))
        for name,raw in self.source.files.items():
            path=self.repo/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
        self.git('-C',str(self.repo),'add','.')
        self.git('-C',str(self.repo),'-c','user.name=Fixture','-c','user.email=fixture@example.invalid',
                 'commit','-qm','synthetic measured source')
        self.head=self.git('-C',str(self.repo),'rev-parse','HEAD')
        with patch.object(sources,'BASE',self.head),patch.object(proofs,'BASE',self.head),patch.object(git_reads,'_live',synthetic):
            self.plan,self.row,self.record,_=proofs.record(self.source)
        self.state=self.workspace/'state';inventory(self.source.state,self.state,state=True)
        shutil.rmtree(self.source.state/'plan-scope-artifacts')
        shutil.rmtree(self.source.state/'plan-scope-proof-files')
        self.provider=Provider.__new__(Provider)
        self.provider.plan=self.plan;self.provider.state=self.state;self.provider.repo=self.repo
        self.provider.owner=None;self.provider.inputs={}
        shutil.copytree(SUP,self.tools,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        transport.install(self.workspace,self.tools)

    def git(self,*args):
        return subprocess.run(['/usr/bin/git',*args],env=self.env,capture_output=True,text=True,check=True).stdout.strip()

    @contextmanager
    def guarded(self):
        with (patch.object(tempfile,'tempdir',str(self.workspace/'tmp')),
              transport.guarded(self.workspace,self.tools,self.repo,dict(pr=7,head=self.head,product_base=self.head)),
              boundary.confined(self.workspace,SUP.parent)):
            yield self.provider
