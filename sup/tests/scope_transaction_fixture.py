"""Injected Python-only transactions over full synthetic proofs; never live models."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from isolate_parts import scope_contract as sc
from scope_production.adapters import Models
from scope_production import contract,proofs
from sup.tests.scope_contract_fixture import Provider,BASE,example
from sup.tests.scope_proof_records_fixture import sealed

SUP=Path(__file__).resolve().parents[1]


class TransactionFixture(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_authority_fixture import AuthorityFixture
        self.authority=AuthorityFixture();self.authority.setUp();self.addCleanup(self.authority.doCleanups)
        f=self.authority.f;e=self.authority.e
        f.row.update(kind='PR',expected_files=['docs/original.md'],expected_files_open=['the detector test'])
        f.save_plan();e.ledger([]);(f.root/'plan-completions.tsv').unlink()
        self.plan=self.authority.plan();self.row=next(s for s in self.plan['slices'] if s['slice_id']=='S1')
        self.p=self.authority.provider(self.plan);self.root=self.p.state;self.calls=[]

    def model(self,agent,stage,request):
        self.calls.append((agent,stage,copy.deepcopy(request)))
        if stage=='discover':answer=dict(inspect=['docs/source.md'])
        elif stage=='measure':answer=self.authority.model(agent,stage,request)['answer']
        else:answer=dict(outcome='PASS',findings=[],reason='Compared every open entry, original path and source citation')
        return dict(identity=dict(agent=agent,model='fake-'+agent,instance=stage+'-'+str(len(self.calls))),answer=answer)

    def record(self):
        return json.loads((self.root/'plan-scopes'/(self.row['slice_id']+'.json')).read_bytes())


class FixtureEffects(Models):
    def __init__(self,provider,callback):
        super().__init__(state=provider.state,provider=provider,codex_model='fake-Codex',claude_model='fake-Claude')
        self.callback=callback

    def prepare(self,agent,stage,subject):
        # Test-only proof construction; production Models keeps admission/lease.
        source=subject['proposal'] if stage.startswith('review-') else subject
        raw=sc.encoded(dict(version=1,kind='SCOPED_ANALYSIS',nonce=uuid.uuid4().hex,
            base=source['base'],agent=agent,model=self.models[agent],stage=stage,request=subject))
        sc.request(raw,sc.digest(raw),base=source['base'],agent=agent,model=self.models[agent])
        return raw

    def prerequisites(self):pass

    def execute(self,raw,lock_fd):
        os.fstat(lock_fd)
        envelope=json.loads(raw);agent=envelope['agent'];stage=envelope['stage']
        result=self.callback(agent,stage,envelope['request'])
        _,directory,config=sealed(self.provider,stage,envelope['request'],result['answer'],
                                  agent=agent,instance=result['identity']['instance'],raw=raw)
        # Production recovery locates exact receipts under isolation/run_id.
        target=self.state/'isolation'/config['run_id'];target.parent.mkdir(exist_ok=True)
        directory.rename(target)
        reference=proofs.capture(self.state,target,raw)
        return self.consume(reference,raw)
