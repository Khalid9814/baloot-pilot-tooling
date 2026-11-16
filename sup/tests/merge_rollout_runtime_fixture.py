"""Real chained Owner/store; only live landing/PR observations are synthetic.

This small fixture does not stand in for the separate landed Task/probe journey.
It never patches approval, current receipt validation, CAS or Completion results.
"""
from contextlib import ExitStack
import copy
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import patch
from sup.tests import merge_rollout_fixture as original
from health_parts import merge_rollout_runtime as runtime
from plan_owner import Owner


class Fixture:
    def __init__(self,root):
        self.f=original.Fixture(root);self.root=self.f.root;self.state=self.f.state
        for old,name,field in ((self.f.ledger,'claude-ledger.md','ledger'),
                               (self.f.chain,'owner-answers.chain.tsv','chain')):
            target=self.root/name;old.rename(target);setattr(self.f,field,target)
        self.f.owner=Owner({},self.f.ledger.read_text,self.f.chain.read_text,
                           expected_head=lambda:self.f.anchor_now(),state=self.state)
        from plan_owner import CHAIN
        self.f.anchor_now=lambda:CHAIN.checkpoint_head(self.f.checkpoint)
        self.repo=self.root/'repo';self.repo.mkdir()
        self.context=SimpleNamespace(state=self.state,tasks=self.root,owner_checkpoint=self.f.checkpoint,
            deployment=self.root/'deployment',tooling_commit=self.f.binding['tooling_commit'],
            product_repo=self.repo,pr=7,plan=self.root/'master-plan.json')
        self.stack=ExitStack()
        self.stack.enter_context(patch.object(runtime,'entry_context',side_effect=self.entry))
        self.stack.enter_context(patch.object(runtime,'observe_source',side_effect=self.observation))
        self.stack.enter_context(patch('health_parts.merge_probe_context.verified_landing',
                                       return_value=self.root/self.f.binding['generation']))
        self.stack.enter_context(patch.object(runtime.time,'time',side_effect=lambda:self.f.now))

    def entry(self,*,repo=None,pr=None,product_repo=None):
        value=copy.copy(self.context)
        if pr is not None:value.pr=pr
        if product_repo is not None:value.product_repo=Path(product_repo)
        return value

    def observation(self,context):
        if context.product_repo!=self.repo:raise ValueError('actual product route differs')
        binding=dict(self.f.binding,pr=context.pr)
        return dict(binding=binding,owner_checkpoint=self.f.anchor_now(),source_manifest_sha256='9'*64,
                    product_repository_identity=[1,2])

    def close(self):self.stack.close()

    def stage(self):
        raw,receipt=self.f.approve()
        identity=runtime.install_stage(raw,receipt)
        return raw,receipt,identity

    def snapshot(self):
        return {str(p.relative_to(self.state)):p.read_bytes() for p in self.state.rglob('*') if p.is_file()}

    def current(self):return runtime.Current(self.context,self.observation(self.context),time.monotonic())
