"""Selector-only dispatch for retained Task close reconciliation."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.tests import test_plan_enforcement as fixtures


class TaskCloseConsumers(fixtures.Base):
    def args(self, **changes):
        plan = dict(slices=[fixtures.sl('TASK', 1)])
        path = self.root / 'plan.json'
        path.write_text(json.dumps(plan))
        values = dict(state=str(self.state), repo=str(self.root), plan=str(path),
            completions=str(self.root / 'completions'), receipt=str(self.root / 'receipt'),
            agreements=str(self.root / 'agreements'), prs_json=None, merged_json=None,
            merged_since=None, plan_obj=plan, cmd='choose', slice_id='TASK')
        values.update(changes)
        return argparse.Namespace(**values)

    def setup_task(self):
        root = self.state / 'task-leases'
        root.mkdir(exist_ok=True)
        (root / 'CLOSED-TASK.json').write_text('{}')

    def run_env(self, args, provider_row, reconcile):
        def process(argv, **kwargs):
            output = fixtures.BASE + '\n' if 'rev-parse' in argv else (
                fixtures.BASE + ' refs/heads/main\n' if 'ls-remote' in argv else '')
            return subprocess.CompletedProcess(argv, 0, output, '')

        with patch.object(fixtures.PN, 'TASKS', self.root), \
                patch.object(fixtures.PN, 'gh', side_effect=lambda _state, argv: (
                    json.dumps(provider_row) if argv[-1].startswith('repos/') else '[]')), \
                patch.object(fixtures.PN, 'fetch_all_merged', return_value=[]), \
                patch.object(fixtures.PN.subprocess, 'run', side_effect=process), \
                patch('task_close.records.load', side_effect=lambda p: (
                    dict(task_code='CLOSED-TASK', pr=123, generation='a' * 32)
                    if Path(p).name == 'CLOSED-TASK.json' else None)), \
                patch('task_close.close.reconcile', side_effect=reconcile):
            return fixtures.PN.real_env(args)

    def test_selector_reconciles_only_closed_unmerged_bound_task(self):
        self.setup_task()
        reconcile = __import__('unittest.mock').mock.Mock()
        self.run_env(self.args(), {'state': 'closed', 'merged': False}, reconcile)
        reconcile.assert_called_once_with(self.state, self.root, 123, wake=reconcile.call_args.kwargs['wake'])

    def test_open_and_merged_rows_are_silent(self):
        self.setup_task()
        for row in ({'state': 'open', 'merged': False}, {'state': 'closed', 'merged': True}):
            reconcile = __import__('unittest.mock').mock.Mock()
            self.run_env(self.args(), row, reconcile)
            reconcile.assert_not_called()

    def test_snapshot_and_nonselector_callers_do_not_observe_task(self):
        self.setup_task()
        snapshot = self.root / 'prs.json'
        snapshot.write_text('[]')
        for args in (self.args(prs_json=str(snapshot)), self.args(cmd=None, slice_id=None)):
            reconcile = __import__('unittest.mock').mock.Mock()
            self.run_env(args, {'state': 'closed', 'merged': False}, reconcile)
            reconcile.assert_not_called()

    def test_uncertain_task_blocks_dependents_through_resolved_edges_only(self):
        self.setup_task()
        args = self.args()
        args.plan_obj['slices'] = [
            fixtures.sl('CLOSED-TASK', 1),
            fixtures.sl('DEPENDENT', 2, depends_on_resolved=['CLOSED-TASK']),
            fixtures.sl('UNRELATED', 3),
        ]
        reconcile = __import__('unittest.mock').mock.Mock(
            side_effect=ValueError('terminal remote observation uncertain; custody retained'))
        env = self.run_env(args, {'state': 'closed', 'merged': False}, reconcile)
        self.assertEqual(env.terminal_problem('CLOSED-TASK'),
            'terminal Task close uncertain; custody retained')
        self.assertEqual(env.terminal_problem('DEPENDENT'),
            'terminal Task close uncertain; custody retained')
        self.assertIsNone(env.terminal_problem('UNRELATED'))
