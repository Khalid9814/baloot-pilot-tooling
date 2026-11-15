"""Hosted full CLI/catalog fixture: no live model or external service fallback.

The fixture seeds four synthetic full-verifier receipts, then parks its seed
transaction outside the active ledger. Actual remedy dispatch invokes the real
CLI main in-process so the test's explicit V53/Owner fixture stays in one scope.
Physical guardian/process inheritance is independently covered by Stage3 tests.
"""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests.test_plan_enforcement import PN
from scope_production import contract
import plan_receipt
import plan_remedy as R

SUP=Path(__file__).resolve().parents[1]


class JourneyFixture(AuthorityFixture):
    def setUp(self):
        super().setUp();self.child_calls=[];self.cli_errors=[];self.before_cli=None
        self.a=SimpleNamespace(root=SUP.parent,state=self.state,repo=self.f.root,base=self.f.base,
            plan=self.f.root/'master-plan-v53.json',completions=self.f.root/'plan-completions.tsv',
            ledger=self.f.root/'claude-ledger.md',chain=self.f.root/'owner-answers.chain.tsv',
            config=None,scope_config=None,scope_proof_catalog=self.state/'full-scope-catalog.json',
            codex_model='fake-Codex',claude_model='fake-Claude')
        approved=patch.object(plan_receipt,'APPROVED',self.f.digest);approved.start();self.addCleanup(approved.stop)
        env=patch.dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT_LOG=str(self.state/'fixture-log.txt'))
        env.start();self.addCleanup(env.stop)
        self.start_authority()
        # CLI preflight is real, including pinned plan and chained owner waiver.
        # The fixture-specific pin above changes no production command/flag.
        plan=self.measure();p=self.provider(plan)
        wrapper=json.loads((self.state/'plan-scopes/CHILD.json').read_bytes())
        payload=contract.record_artifact(p,wrapper['proposal'])
        reviews=[contract.record_artifact(p,ref) for ref in wrapper['reviews']]
        refs=[payload['discovery_proof'],payload['measurement_proof'],*[r['proof'] for r in reviews]]
        self.a.scope_proof_catalog.write_text(json.dumps(dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=refs)))
        (self.state/'plan-scopes').rename(self.state/'catalog-seed-scopes')
        (self.state/'plan-scope-measurements').rename(self.state/'catalog-seed-transactions')
        directory=self.state/'plan-packets';directory.mkdir()
        self.packet=directory/'CHILD.md';self.packet.write_bytes(b'Original partial candidate; never source authority.\n')
        self.original=self.packet.read_bytes()

    def start_authority(self):
        stamp='2026-11-12T00:00:05Z'
        block='- '+stamp+' OWNER chat PLAN-START-WITHOUT-RECEIPT Question: «Start this exact approved fixture plan?» Answer verbatim: «نعم»'
        self.e.ledger([*self.e.extra,block])
        (self.state/'plan-start-override').write_text(stamp+'\n')

    def choose(self):
        plan=self.plan();p=self.provider(plan)
        env=PN.Env(self.state,[],[],lambda n:False,lambda b:0,lambda p:'unused',lambda *args:(0,''))
        env.completion=self.engine(plan,p)
        return PN.evaluate(plan,[],env)

    def cli_transport(self,argv,env,fd,root,sid,timeout):
        self.child_calls.append(list(argv));self.assertEqual(Path(argv[1]),SUP/'plan-scope.py')
        self.assertEqual(sid,'CHILD');self.assertEqual(root,SUP.parent);self.assertGreater(timeout,0)
        self.assertEqual(int(argv[argv.index('--reservation-fd')+1]),fd)
        self.assertEqual(os.fstat(fd).st_ino,(self.state/'plan-remedy.lock').stat().st_ino)
        if self.before_cli:self.before_cli()
        spec=importlib.util.spec_from_file_location('scope_journey_cli',SUP/'plan-scope.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with patch.dict(os.environ,env),patch.object(sys,'argv',argv[1:]),\
                contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
            try:return module.main()
            except ValueError as error:
                self.cli_errors.append(str(error));return 1  # Uncaught Python validation errors exit 1; no model fallback.

    def tick(self,report):
        now=int(time.time())
        (self.state/'load-level').write_text(f'LEVEL=green\nSLOTS=5\nVITEST_WORKERS=4\nUPDATED={now}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')
        with patch.object(R,'run_child',side_effect=self.cli_transport),\
                patch.object(R.subprocess,'check_output',return_value=self.f.base+'\n'),\
                patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('catalog must never invoke a live model')) as boundary:
            result=R.tick(report,self.a)
        boundary.assert_not_called();return result
