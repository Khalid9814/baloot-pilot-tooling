"""Chooser closure, public dependency injection and original function bodies."""
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from sup.checks.function_extraction import verify
from sup.tests.test_plan_enforcement import PN, SUP


class ChooserExtraction(unittest.TestCase):
    def test_original_functions_and_signatures_are_preserved(self):
        self.assertEqual(verify(SUP.parent,'sup/plan-next.py',
                                'sup/plan_next_parts/extraction.json'),27)

    def test_nested_git_resolves_public_entry_location_and_injected_runner(self):
        with patch.object(PN,'__file__','/private/sup/plan-next.py'), \
             patch.object(PN.subprocess,'run',return_value=subprocess.CompletedProcess([],1)) as run:
            self.assertIsNone(PN.git_merges_since(Path('/private/repo'),'a'*40))
        self.assertEqual(run.call_args.args[0][1],'/private/sup/pilot_git.py')

    def test_legacy_receipt_covers_every_extracted_executable_module(self):
        declared={p.relative_to(PN.PILOT).as_posix() if p.is_relative_to(PN.PILOT)
                  else p.relative_to(SUP.parent).as_posix() for p in PN.RECEIPT_FILES}
        actual={p.relative_to(SUP.parent).as_posix()
                for package in ('plan_next_parts','agreement_producer_parts','scope_production')
                for p in (SUP/package).glob('*.py')}
        actual.update('sup/'+name for name in ('agreement_producer.py','agreement-producer.py',
                      'agreement_inputs.py','agreement_sources.py','plan_agreement.py','plan_remedy.py',
                      'plan_records.py','plan_overlays.py','plan_completion.py',
                      'plan-scope.py','plan_scope.py','plan_scope_resolution.py','pilot_git.py','git_worktree_guard.py'))
        self.assertTrue(actual<=declared)
