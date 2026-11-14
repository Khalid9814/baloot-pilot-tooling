"""Regression coverage for stale supervisor work and exact-head evidence."""
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import action, stamp
from conductor import load_config, main, owner_actions, pr_actions, render
from dispositions import record_disposition
from github_io import GitHub
from pr_state import classify, open_threads
from telemetry import legacy_signals, result_signals

NOW = '2026-10-31T11:00:00Z'
EARLIER = '2026-10-31T09:00:00Z'
LATER = '2026-10-31T10:00:00Z'
OWNER = 'Khalid9814'


class DispositionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'conductor').mkdir()
        self.config = load_config(ROOT)
        self.config['paths']['tasks'] = str(self.root)
        self.snapshot = {'open_prs': [], 'supervisor_comments': []}

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text, at=EARLIER):
        path = self.root / name
        path.write_text(text)
        os.utime(path, (stamp(at).timestamp(),) * 2)
        return path

    def result(self, task, at=EARLIER):
        return self.write(task + '-result.md',
                          'NEEDS-CLAUDE: https://github.com/Khalid9814/baloot-platform/issues/929#issuecomment-12345\n'
                          'STATE: SCOPE_REQUEST\nHEAD: -   PR: -\nDECISION_NEEDED: none\nSCOPE: requested: apps/api/a.ts\n', at)

    def signals(self):
        return result_signals(self.config, {'running': {}}, self.snapshot, NOW)

    def test_recorded_disposition_expires_when_task_reports_a_new_blocker(self):
        self.result('task')
        (self.root / 'conductor/dispositions.json').write_text(json.dumps({
            'task': {'at': LATER, 'by': OWNER, 'note': 'Scope agreed'}}))
        self.assertEqual(self.signals(), [])
        self.result('task', NOW)
        self.assertEqual(self.signals()[0]['id'], 'scope-task')

    def test_successor_tasks_and_later_results_replace_old_scope_requests(self):
        for old, new in [('task', 'taskb'), ('task', 'taskc'), ('fix1504j', 'fix1504k'),
                         ('fix1504k', 'fix1504l'), ('impl-v14api14', 'impl-v14api14b'),
                         ('impl-v14api14b', 'impl-v14api14c'), ('m0038', 'm0038-split'),
                         ('fix-sec04-agg', 'fix-sec04-agg2'), ('plan100-verify', 'plan100-verify2')]:
            with self.subTest(old=old, new=new):
                self.result(old)
                self.write(new + '.md', 'MODEL: sol\nTASK ' + new + ' — continuation\n', LATER)
                self.assertEqual(self.signals(), [])
                (self.root / (new + '.md')).unlink()
                self.write(new + '-last.md', 'Completed assessment.', LATER)
                self.assertEqual(self.signals(), [])
                (self.root / (new + '-last.md')).unlink()
                (self.root / (old + '-result.md')).unlink()

    def test_earlier_or_similarly_named_work_never_dispositions_a_result(self):
        self.result('impl-v14api14b', LATER)
        self.write('impl-v14api14a.md', 'TASK impl-v14api14a\n', NOW)
        self.write('impl-v14api14c.md', 'TASK impl-v14api14c\n', EARLIER)
        self.write('impl-v14api14body.md', 'TASK impl-v14api14body\n', NOW)
        self.assertEqual(self.signals()[0]['id'], 'scope-impl-v14api14b')

    def test_numbered_roadmap_items_and_openers_are_independent(self):
        for old, new in [('conductor-lr-026', 'conductor-lr-185'), ('opener1032', 'opener1035'), ('lr-15', 'lr-152')]:
            with self.subTest(old=old, new=new):
                self.result(old)
                self.write(new + '.md', 'TASK ' + new + '\n', LATER)
                self.assertIn('scope-' + old, [row['id'] for row in self.signals()])
                (self.root / (old + '-result.md')).unlink()
                (self.root / (new + '.md')).unlink()

    def test_supervisor_reply_requires_identity_reference_and_time_order(self):
        self.result('task')
        comment = {'id': 888, 'created_at': LATER, 'user': {'login': OWNER},
                   'body': '**Supervisor disposition:** scope for #929 c12345 agreed.'}
        self.snapshot['supervisor_comments'] = [comment]
        self.assertEqual(self.signals(), [])
        for prefix in ['**Supervisor decisions', '**Supervisor dispositions', '**OWNER DECISIONS', '**Claude agreement', '## Claude decisions', '## Claude decision', '## Claude supervisor decisions']:
            self.snapshot['supervisor_comments'] = [{**comment, 'body': prefix + ':** #929 c12345 agreed.'}]
            self.assertEqual(self.signals(), [])
        path = self.root / 'task-result.md'
        original = path.read_text()
        self.write(path.name, original.replace('https://github.com/Khalid9814/baloot-platform/issues/929#issuecomment-12345', '#929 c12345'))
        self.assertEqual(self.signals(), [])
        for field, value in [('created_at', '2026-10-31T08:59:59Z'),
                             ('user', {'login': 'outsider'}),
                             ('body', '**Supervisor disposition:** unrelated c98765'),
                             ('body', 'Unapproved proposal for c12345')]:
            with self.subTest(field=field, value=value):
                self.snapshot['supervisor_comments'] = [{**comment, field: value}]
                self.assertEqual(self.signals()[0]['id'], 'scope-task')

    def test_last_artifact_suppresses_native_and_legacy_silent_exit(self):
        self.write('feeder.log', EARLIER + ' task started 123 (1/6)\n')
        self.write('task-last.md', 'Assessment delivered.', LATER)
        self.assertEqual(self.signals(), [])
        from types import SimpleNamespace
        watchdog = SimpleNamespace(check=lambda: ['ALERT SILENT-EXIT task: no result'])
        with patch('telemetry.importlib.import_module', side_effect=[watchdog, SimpleNamespace()]):
            self.assertEqual(legacy_signals(self.config, self.root, dry=True), [])

    def test_disposition_cli_records_note_without_running_a_cycle(self):
        directory = self.root / 'conductor'
        with patch('conductor.DIRECTORY', directory), patch('sys.argv', [
                'conductor.py', '--disposition', 'silent-task', '--note', 'Assessment delivered']), \
                patch('conductor.cycle') as run, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(), 0)
        run.assert_not_called()
        record = json.loads((directory / 'dispositions.json').read_text())['task']
        self.assertEqual(record['note'], 'Assessment delivered')
        self.assertTrue(record['by'])
        self.assertLessEqual(stamp(record['at']), stamp())

    def test_disposition_preserves_unrelated_open_results(self):
        self.result('sec04-ss')
        self.result('handled')
        (self.root / 'conductor/dispositions.json').write_text(json.dumps({
            'handled': {'at': LATER, 'by': OWNER, 'note': 'Scope agreed'}}))
        self.assertEqual([row['id'] for row in self.signals()], ['scope-sec04-ss'])

    def test_cli_disposition_preserves_subsecond_order_after_a_fresh_result(self):
        self.result('task', '2026-10-31T09:00:00.500000Z')
        with patch('dispositions.stamp', side_effect=lambda value=None: stamp(value if value is not None else '2026-10-31T09:00:00.900000Z')):
            record_disposition(self.root / 'conductor', 'task', 'Agreed immediately after delivery')
        self.assertEqual(self.signals(), [])

    def test_legacy_narrative_after_compact_result_does_not_hide_unresolved_scope(self):
        self.result('sec04-ss')
        self.write('sec04-ss-last.md', 'SCOPE_REQUEST: approval still needed.', LATER)
        self.assertEqual(self.signals()[0]['id'], 'scope-sec04-ss')


class ReviewNoiseTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(ROOT)
        self.pr = json.loads((ROOT / 'tests/fixtures/pr.json').read_text())
        self.sha = self.pr['head']['sha']

    def comment(self, body, ident=999, at=LATER, owner=OWNER):
        return dict(id=ident, body=body, created_at=at, user={'login': owner})

    def test_review_heading_and_reversed_head_label_bind_current_pass(self):
        for title in ['## Claude independent review', '## Independent Claude review']:
            for label in ['Head reviewed:', 'Reviewed head:', 'exact head', 'head:', 'PR #42 —']:
                with self.subTest(title=title, label=label):
                    self.pr['comments'] = [self.comment(f'{title}\n\n{label} `{self.sha}`\n**Verdict: PASS**')]
                    self.pr['draft'] = True
                    status = classify(self.pr, {'gate': 15368}, self.config, NOW)
                    self.assertTrue(status['claude_pass'])
                    self.assertNotIn(status['state'], ['STALE_REVIEW', 'DRAFT_NEEDS_REVIEW'])

    def test_reassessment_and_current_head_survive_a_later_old_head_receipt(self):
        self.pr['comments'] = [
            self.comment(f'## Claude independent review: ADDENDUM for head `{self.sha}`\n'
                         '**Re-assessed verdict: PASS**', at=EARLIER),
            self.comment('REVIEWER RECEIPT ' + 'b' * 40 + ': PASS\n' + self.config['github']['claude_attribution'], ident=1000)]
        self.assertTrue(classify(self.pr, {'gate': 15368}, self.config, NOW)['claude_pass'])
        self.pr['comments'].append(self.comment(f'## Independent Claude review\nReviewed head: {self.sha}\nVerdict: FAIL', ident=1001))
        self.assertFalse(classify(self.pr, {'gate': 15368}, self.config, NOW)['claude_pass'])

    def test_unauthorized_or_old_head_pass_never_counts(self):
        for sha, owner in [('b' * 40, OWNER), (self.sha, 'outsider')]:
            self.pr['comments'] = [self.comment(f'## Claude independent review\nHead reviewed: {sha}\nVerdict: PASS', owner=owner)]
            self.assertFalse(classify(self.pr, {'gate': 15368}, self.config, NOW)['claude_pass'])

    def test_pr_level_owner_deferred_thread_reference_is_scoped(self):
        self.pr['threads'] = [dict(id='T', isResolved=False, comments={'nodes': [
            {'body': 'SET u&"TimeZone" bypass', 'url': 'https://github.com/o/r/pull/42#discussion_r4428431405',
             'author': {'login': 'bot'}}]})]
        self.pr['comments'].append(self.comment('OWNER_DEFERRED to #1517: u&"TimeZone" thread 4428431405 stays open.'))
        self.assertEqual(open_threads(self.pr, self.config), [])
        self.pr['comments'][-1]['body'] = 'OWNER_DEFERRED to #1517: a different thread 4428431406.'
        self.assertEqual(open_threads(self.pr, self.config), ['T'])
        self.pr['comments'][-1] = self.comment('OWNER_DEFERRED to #1517: thread 4428431405.', owner='outsider')
        self.assertEqual(open_threads(self.pr, self.config), ['T'])

    def test_followup_issue_authoritatively_maps_thread_to_this_pr_only(self):
        self.pr['threads'] = [dict(id='T', isResolved=False, comments={'nodes': [
            {'body': 'SQL tag alias', 'url': 'https://github.com/o/r/pull/42#discussion_r4423674979'}]})]
        self.pr['deferred_issues'] = [dict(number=1517, user={'login': OWNER},
            body='OWNER_DEFERRED F6 of PR #42: bot thread 4423674979.', comments=[])]
        self.assertEqual(open_threads(self.pr, self.config), [])
        self.pr['deferred_issues'][0]['body'] = 'OWNER_DEFERRED F6 of PR #1504: bot thread 4423674979.'
        self.assertEqual(open_threads(self.pr, self.config), ['T'])

    def test_waiting_for_bot_or_ci_has_no_immediate_claude_action(self):
        self.pr['checks'][0].update(status='in_progress', conclusion=None)
        status = classify(self.pr, {'gate': 15368}, self.config, NOW)
        rows = pr_actions(self.pr, status, self.config, NOW)
        report = render(rows, None, self.config, NOW, 'DRY RUN')
        self.assertNotIn('pr-42 |', report)

    def test_real_1504_evidence_waives_only_the_three_owner_deferred_threads(self):
        pr = json.loads((ROOT / 'tests/fixtures/owner-deferred-1504.json').read_text())
        status = classify(pr, {'gate': 15368}, self.config, NOW)
        self.assertTrue(status['claude_pass'])
        self.assertNotIn(status['state'], ['STALE_REVIEW', 'DRAFT_NEEDS_REVIEW'])
        self.assertEqual(status['open_threads'], ['PRRT_kwDOSYPzxs6yMUEG', 'PRRT_kwDOSYPzxs6yMUEJ'])
        pr['threads'] = pr['threads'][:3]
        self.assertEqual(open_threads(pr, self.config), [])
        pr['deferred_issues'] = []
        pr['comments'] = pr['comments'][:1]
        self.assertEqual(len(open_threads(pr, self.config)), 3)


class ReportNoiseTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(ROOT)

    def test_only_root_governance_paths_are_reserved(self):
        from backlog import admission
        row = json.loads((ROOT / 'tests/fixtures/selection.json').read_text())['row']
        for path in ['apps/api/src/game/AGENTS.md', 'apps/api/src/platform/AGENTS.md', 'apps/mobile/lib/auth/AGENTS.md']:
            row['paths'] = [path]
            self.assertEqual(admission(row, set(), [], {}, {}, self.config), '')
        for path in ['AGENTS.md', 'CLAUDE.md', 'docs/agents/GOVERNANCE.md']:
            row['paths'] = [path]
            self.assertIn('owner-reserved', admission(row, set(), [], {}, {}, self.config))

    def test_report_caps_sorts_and_groups_without_losing_later_counts(self):
        rows = [action('urgent-' + str(i), 'urgent', 'reason', 'Claude: review', i % 2) for i in range(20)]
        rows += [action('low', 'later work', 'reason', 'next', 2), action('auto', 'Queued work', 'reason', 'next', 1, 'observation')]
        rows += [action('inactive-' + str(i), f'#{i} inactive', 'same', 'Claude: inspect', 1) for i in range(3)]
        rows += [action('owner-' + str(i), 'decision', 'reason', 'different ' + str(i), i % 2, 'decision') for i in range(12)]
        rows += [action('same-owner', 'same question', 'reason', 'different 0', 0, 'decision')]
        rows += [action('future-owner', 'future', 'reason', 'later', 3, 'reserved')]
        report = render(rows, None, self.config, NOW, 'DRY RUN')
        actions, owners = report.split('ACTIONS:\n')[1].split('\nOWNER:\n')
        self.assertLessEqual(actions.count('- [P'), 15)
        self.assertLessEqual(owners.count('- [P'), 10)
        self.assertNotIn('low |', actions)
        self.assertNotIn('auto |', actions)
        self.assertIn('LATER:', report)
        self.assertIn('LATER: actions=8; owner=3 ', report)
        priorities = [line[4] for line in actions.splitlines() if line.startswith('- [P')]
        self.assertEqual(priorities, sorted(priorities))
        self.assertIn('same-owner', owners)

    def test_inactive_prs_collapse_to_one_line(self):
        rows = [action('inactive-' + str(i), f'#{i} inactive', 'old', 'Claude: inspect', 1) for i in range(3)]
        report = render(rows, None, self.config, NOW, 'DRY RUN')
        self.assertEqual(report.count('- [P1]'), 1)
        self.assertIn('#0, #1, #2', report)

    def test_summary_is_first_and_counts_current_evidence(self):
        metrics = dict(today=12, hour=3, target=5, rolling_hour=4)
        inventory = dict(active={'khalidWorks': ['running'], 'sknana': []},
                         queues={'khalidWorks': ['pending', 'running'], 'sknana': []},
                         free={'khalidWorks': 4, 'sknana': 0})
        statuses = {str(i): dict(state=state, claude_pass=passed, bot={'state': bot}) for i, (state, passed, bot) in enumerate([
            ('MERGE_ELIGIBLE', True, 'clean'), ('DRAFT_NEEDS_REVIEW', False, 'clean'),
            ('DIRTY', True, 'clean'), ('READY_CI_RUNNING', True, 'running')])}
        first = render([], metrics, self.config, NOW, 'LIVE', inventory, statuses).splitlines()[0]
        self.assertTrue(first.startswith('SUMMARY:'))
        for text in ['today=12', 'hour=3/5', 'khalidWorks=2/4', 'MERGE_ELIGIBLE=1', 'Claude review=1', 'bot=1', 'DIRTY=1']:
            self.assertIn(text, first)

    def test_owner_plan_dispositions_keep_remaining_priorities(self):
        rows = [dict(id=ident, priority=rank, owner_decision='Y: approve scope', status='HELD', scope='', title='')
                for ident, rank in [('handled', 0), ('open', 1), ('later', 3)]]
        records = {'handled': dict(at=LATER, by=OWNER, note='Already decided')}
        actions = owner_actions(rows, self.config, records)
        self.assertNotIn('handled', str(actions))
        # Same owner question collapses and retains the highest priority.
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]['priority'], 1)


class GitHubNoiseReadTests(unittest.TestCase):
    def test_collection_reads_supervisor_and_followup_evidence(self):
        api = GitHub(load_config(ROOT))
        calls = []

        def get(endpoint):
            calls.append(endpoint)
            if endpoint == 'rate_limit':
                return {'resources': {'core': {'remaining': 1000}}}
            if '/rulesets/' in endpoint:
                return {'rules': [{'type': 'required_status_checks', 'parameters': {
                    'required_status_checks': [{'context': 'gate', 'integration_id': 15368}]}}]}
            return {'number': 1517, 'body': 'OWNER_DEFERRED', 'user': {'login': OWNER}}

        def items(endpoint, key=None):
            calls.append(endpoint)
            return []

        api.get, api.items = get, items
        with patch('github_io.Path.read_text', return_value='{}'):
            snapshot = api.collect()
        self.assertEqual(snapshot['supervisor_comments'], [])
        for suffix in ['/issues/929/comments?per_page=100', '/issues/1517', '/issues/1517/comments?per_page=100']:
            self.assertTrue(any(endpoint.endswith(suffix) for endpoint in calls))


if __name__ == '__main__':
    unittest.main()
