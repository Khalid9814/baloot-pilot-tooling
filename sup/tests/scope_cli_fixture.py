"""Hosted real root parser/preflight using an explicit chained test-plan waiver."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
from unittest.mock import patch
import plan_receipt
from sup.tests.scope_journey_fixture import JourneyFixture


def run(f,mode,*options):
    JourneyFixture.start_authority(f)
    entry=Path(__file__).resolve().parents[1]/'plan-scope.py'
    spec=importlib.util.spec_from_file_location('scope_closing_cli',entry)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    argv=[str(entry),mode,*map(str,options),'--plan',str(f.f.root/'master-plan-v53.json'),
          '--repo',str(f.f.root),'--state',str(f.state),'--completions',str(f.f.root/'plan-completions.tsv'),
          '--ledger',str(f.f.root/'claude-ledger.md'),'--chain',str(f.f.root/'owner-answers.chain.tsv')]
    output=io.StringIO()
    with patch.object(plan_receipt,'APPROVED',f.f.digest),patch.object(sys,'argv',argv),\
            contextlib.redirect_stdout(output),patch('isolate_parts.scope_runner.invoke',side_effect=AssertionError('reconcile never launches models')):
        result=module.main()
    return result,output.getvalue()
