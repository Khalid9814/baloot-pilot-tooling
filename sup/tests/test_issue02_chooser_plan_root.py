"""Hosted custom-plan routing regressions without Owner/transport overrides."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sup.tests import test_audit8_owner_override as override_fixture
from sup.tests import test_issue02_input_context as context_fixture
from sup.tests.test_plan_enforcement import PN
from agreement_producer_parts import scheduling
from agreement_producer_parts.source_routes import KEY
from plan_audit import Replay
from plan_evidence import Provider
from plan_next_parts import source_context
from plan_owner import CHAIN
import agreement_sources as sources
import plan_receipt


class SelectedPlanRoot(unittest.TestCase):
    def setUp(self):
        self.f = f = override_fixture.OwnerOverride()
        f.setUp(); self.addCleanup(f.doCleanups)
        self.state = f.pilot/'baloot-state'
        self.checkpoint = CHAIN.checkpoint_path(f.chain)
        self.wrong = f.pilot/'wrong-tasks'; self.wrong.mkdir()
        (self.wrong/'claude-ledger.md').write_text('unapproved default owner')
        self.args = SimpleNamespace(plan=f.tasks/sources.V53_FILE, state=self.state,
                                    repo=f.tasks, completions=f.tasks/'plan-completions.tsv',
                                    ledger=None, chain=None, comment_command_json=None,
                                    receipt=f.tasks/'missing-receipt')
        env = patch.dict(os.environ, {'OWNER_CHAIN_CHECKPOINT': str(self.checkpoint)})
        env.start(); self.addCleanup(env.stop)

    def preflight(self):
        with patch.object(self.f.pn, 'TASKS', self.wrong):
            return self.f.pn.executable_problems(self.f.plan, self.args.receipt, [], context=self.args)

    def provider(self):
        return source_context.provider(self.args, self.f.plan, self.state, self.f.tasks,
                                       [], [], self.wrong)

    def test_custom_plan_selects_owner_and_admission_files_without_extra_flags(self):
        self.assertEqual(self.preflight(), [])
        provider = self.provider()
        routes = json.loads(provider.inputs[KEY])
        self.assertEqual(routes['tasks'], str(self.f.tasks))
        self.assertEqual(routes['ledger'], str(self.f.tasks/'claude-ledger.md'))
        self.assertEqual(provider.owner.block('ledger:2026-11-11T20:54:52Z'), override_fixture.START)
        for path in (self.f.tasks/'claude-ledger.md', self.f.chain, self.checkpoint):
            self.assertEqual(provider.inputs[str(path)], path.read_bytes())
        with patch.object(self.f.pn, 'TASKS', self.wrong):
            identity = self.f.pn.admission_inputs(self.args)
        self.assertIn(str(self.f.tasks/'roadmap-current.json'), identity)
        self.assertNotIn(str(self.wrong/'claude-ledger.md'), identity)

    def test_captured_owner_replays_after_selected_sources_are_removed(self):
        self.assertEqual(self.preflight(), [])
        provider = self.provider()
        expected = provider.owner.block('ledger:2026-11-11T20:54:52Z')
        data = dict(provider.inputs, plan=json.dumps(self.f.plan).encode(), merged=b'[]', open=b'[]')
        for path in (self.f.tasks/'claude-ledger.md', self.f.chain, self.checkpoint):
            path.unlink()
        # Every lookup is captured bytes, including Provider construction policy.
        replay = Replay(SimpleNamespace(items=data, read=data.__getitem__),
                        dict(state=str(self.state), repo=str(self.f.tasks)))
        self.assertEqual(replay.owner.block('ledger:2026-11-11T20:54:52Z'), expected)
        self.assertEqual(json.loads(replay.inputs[KEY])['tasks'], str(self.f.tasks))

    def test_authority_mutation_between_preflight_and_real_provider_is_rejected(self):
        self.assertEqual(self.preflight(), [])
        (self.f.tasks/'claude-ledger.md').write_text('changed after preflight')
        with self.assertRaisesRegex(ValueError, 'owner authority changed after preflight'):
            self.provider()

    def test_absent_owner_mode_keeps_its_default_and_detects_materialization(self):
        mode = self.state/'owner-approval-mode'
        self.assertFalse(mode.exists())
        self.assertEqual(self.preflight(), [])
        self.assertEqual(self.args.authority_inputs[str(mode)], b'both\n')
        self.assertEqual(self.args.authority_file_defaults[str(mode)], b'both\n')
        self.assertEqual(self.provider().inputs[str(mode)], b'both\n')
        mode.write_text('telegram-only\n')
        with self.assertRaisesRegex(ValueError, 'owner authority changed after preflight'):
            self.provider()

    def test_selected_owner_revocation_is_not_replaced_by_valid_default_owner(self):
        (self.wrong/'claude-ledger.md').write_text(self.f.ledger)
        (self.wrong/'owner-answers.chain.tsv').write_bytes(self.f.chain.read_bytes())
        self.assertEqual(self.preflight(), [])
        revoked = self.f.ledger + override_fixture.START.replace(
            '2026-11-11T20:54:52Z', '2026-11-12T20:54:52Z').replace('«نعم»', '«لا»')+'\n'
        (self.f.tasks/'claude-ledger.md').write_text(revoked)
        rows = CHAIN.inventory(revoked, self.f.plan)
        self.f.chain.write_text(CHAIN.encode(rows))
        CHAIN.record_checkpoint(self.checkpoint, rows[-1][3], 'fixture:revocation')
        self.assertTrue(self.preflight())

    def test_default_cli_plan_and_legacy_context_keep_default_root(self):
        self.assertEqual(source_context.tasks_root(SimpleNamespace(plan=self.wrong/sources.V53_FILE),
                                                   self.wrong), self.wrong)
        self.assertEqual(source_context.tasks_root(SimpleNamespace(), self.wrong), self.wrong)


class PlanOnlyChooser(unittest.TestCase):
    def test_actual_cli_admits_with_plan_and_completions_without_owner_flags(self):
        f = context_fixture.CurrentInputContext(); f.setUp(); self.addCleanup(f.doCleanups)
        e = f.e
        f.f.plan['generated'] = '2026-11-12'
        f.f.plan.setdefault('execution_policy', {})['completion_records'] = True
        f.f.row['depends_on'] = []
        f.f.save_plan(); e.child['status'] = 'TODO'; e.seal()
        e.ledger(e.extra+[override_fixture.START])
        (e.state/'plan-start-override').write_text('2026-11-11T20:54:52Z\n')
        args = SimpleNamespace(plan=f.f.root/sources.V53_FILE, state=e.state, repo=f.f.root,
                               completions=f.f.root/'plan-completions.tsv',
                               agreements=f.f.root/'agreements', plan_next_command_json=None)
        command = scheduling.command(args, Path(__file__).resolve().parents[2])
        for option in ('--ledger', '--chain', '--comment-command-json'):
            self.assertNotIn(option, command)
        def process(argv, **kwargs):
            output = f.f.base+' refs/heads/main\n' if 'ls-remote' in argv else f.f.base+'\n' if 'rev-parse' in argv else ''
            return subprocess.CompletedProcess(argv, 0, output, '')
        output, error = io.StringIO(), io.StringIO()
        with patch.object(plan_receipt, 'APPROVED', f.f.digest), patch.object(PN, 'TASKS', f.f.root/'wrong'), \
             patch.object(PN, 'fetch_all_merged', return_value=[]), patch.object(PN, 'gh', return_value='[]'), \
             patch.object(PN.subprocess, 'run', side_effect=process), patch.object(Provider, 'queue_tasks', return_value={}), \
             redirect_stdout(output), redirect_stderr(error):
            code = PN.main(command[2:])
        self.assertEqual(code, 0, error.getvalue()+output.getvalue())
        report = json.loads(output.getvalue())
        self.assertEqual(report['result'], 'AGREEMENT_REPORT')
        self.assertIn('CHILD', {row['slice_id'] for row in report['packet_requests']})
        self.assertFalse(list(e.state.glob('plan-packets/*.md')))


if __name__ == '__main__': unittest.main()
