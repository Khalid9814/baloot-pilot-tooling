"""Hosted source routing tests: current authority, real chooser, captured replay."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_issue02_input_context as context_fixture
from sup.tests import test_audit8_owner_override as override_fixture
from sup.tests.test_plan_enforcement import PN
from agreement_producer_parts import input_context, scheduling
from agreement_producer_parts.source_routes import KEY
from plan_audit import Replay
from plan_evidence import Provider
from plan_owner import CHAIN
import agreement_sources as sources
import plan_receipt


class SourceRouting(unittest.TestCase):
    def test_preflight_uses_explicit_owner_and_state_and_rejects_revocation(self):
        f = override_fixture.OwnerOverride(); f.setUp(); self.addCleanup(f.doCleanups)
        state = f.pilot/'alternate-state'; state.mkdir()
        (state/'plan-start-override').write_bytes(f.marker.read_bytes())
        ledger = f.tasks/'explicit-owner.md'; ledger.write_text(f.ledger)
        chain = f.tasks/'explicit-chain.tsv'; chain.write_bytes(f.chain.read_bytes())
        checkpoint = CHAIN.checkpoint_path(chain)
        checkpoint.write_bytes(CHAIN.checkpoint_path(f.chain).read_bytes())
        args = SimpleNamespace(plan=f.tasks/'plan.json', state=state, repo=f.tasks,
                               ledger=ledger, chain=chain, completions=f.tasks/'records.tsv',
                               comment_command_json=None, receipt=f.tasks/'missing')
        (f.tasks/'claude-ledger.md').write_text('poisoned defaults')
        with patch.object(f.pn, 'PILOT', f.pilot), patch.object(f.pn, 'TASKS', f.pilot/'wrong-tasks'):
            self.assertEqual(f.pn.executable_problems(f.plan, args.receipt, [], context=args), [])
            self.assertTrue((state/'plan-start-override-status.json').exists())
            self.assertFalse((f.pilot/'baloot-state/plan-start-override-status.json').exists())
            for path in (ledger, chain, checkpoint):
                self.assertEqual(args.authority_inputs[str(path)], path.read_bytes())
            revoked = f.ledger + override_fixture.START.replace('2026-11-11T20:54:52Z', '2026-11-12T20:54:52Z').replace('«نعم»', '«لا»')+'\n'
            ledger.write_text(revoked); rows=CHAIN.inventory(revoked,f.plan)
            chain.write_text(CHAIN.encode(rows)); CHAIN.record_checkpoint(checkpoint,rows[-1][3],'fixture:revocation')
            self.assertTrue(f.pn.executable_problems(f.plan, args.receipt, [], context=args))
            self.assertFalse((state/'plan-start-override-status.json').exists())

    def inputs(self):
        f=context_fixture.CurrentInputContext();f.setUp();self.addCleanup(f.doCleanups)
        return f



    def test_default_command_preserves_adapters_and_explicit_inputs_affect_admission_identity(self):
        f=self.inputs();paths,checkpoint=f.explicit()
        args=SimpleNamespace(**paths,state=f.e.state,repo=f.f.root,receipt=f.f.root/'receipt',
                             agreements=f.f.root/'agreements',plan_next_command_json=None,
                             comment_command_json='["fixture-comment"]')
        command=scheduling.command(args,Path(__file__).resolve().parents[2])
        for key in ('ledger','chain','completions','comment_command_json'):
            self.assertEqual(command[command.index('--'+key.replace('_','-'))+1],str(getattr(args,key)))
        with patch.object(PN,'TASKS',f.f.root/'wrong'):
            before=PN.admission_inputs(args)
            self.assertIn(str(checkpoint),before)
            paths['ledger'].write_text('different current owner')
            self.assertNotEqual(before,PN.admission_inputs(args))

    def test_actual_default_chooser_admits_reviewed_child_with_explicit_sources(self):
        f=self.inputs();e=f.e
        f.f.plan['generated']='2026-11-12'
        f.f.plan.setdefault('execution_policy',{})['completion_records']=True
        f.f.row['depends_on']=[]
        f.f.save_plan(); e.child['status']='TODO';e.seal();e.ledger(e.extra+[override_fixture.START])
        (e.state/'plan-start-override').write_text('2026-11-11T20:54:52Z\n')
        paths,checkpoint=f.explicit()
        args=SimpleNamespace(**paths,state=e.state,repo=f.f.root,agreements=f.f.root/'agreements',
                             plan_next_command_json=None,comment_command_json='["fixture-comment"]')
        command=scheduling.command(args,Path(__file__).resolve().parents[2])
        def process(argv,**kwargs):
            if argv==['fixture-comment']:return f.comment_adapter(argv,**kwargs)
            output=f.f.base+' refs/heads/main\n' if 'ls-remote' in argv else f.f.base+'\n' if 'rev-parse' in argv else ''
            return subprocess.CompletedProcess(argv,0,output,'')
        output,error=io.StringIO(),io.StringIO()
        with patch.object(plan_receipt,'APPROVED',f.f.digest), patch.object(PN,'TASKS',f.f.root/'wrong'), \
             patch.object(PN,'fetch_all_merged',return_value=[]),patch.object(PN,'gh',return_value='[]'), \
             patch.object(PN.subprocess,'run',side_effect=process),patch.object(Provider,'queue_tasks',return_value={}), \
             redirect_stdout(output),redirect_stderr(error):
            code=PN.main(command[2:])
        self.assertEqual(code,0,error.getvalue()+output.getvalue())
        report=json.loads(output.getvalue())
        self.assertEqual(report['result'],'AGREEMENT_REPORT')
        self.assertIn('CHILD',{r['slice_id'] for r in report['packet_requests']})
        self.assertFalse(list(e.state.glob('plan-packets/*.md')))


if __name__ == '__main__': unittest.main()
