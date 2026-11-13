import copy
import hashlib
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backlog import pr_matches
from common import ClosedError, stamp
from conductor import load_config
from plan_catalog import complete_packet, expected_paths, packet_index
from plan_feed import cycles, feed_cycle, render_report
from plan_observe import RestSnapshot, capacity, overlap_check


def row(ident='T-1', **changes):
    value = dict(id=ident, parent_row='LR-999', title='Bounded test slice', est_lines=320,
                 logic_lines=120, deps=[], model_tier='luna', machine='either', track='rest',
                 status='READY_AFTER', packet_ref=None, paths=['apps/api/src/' + ident.lower() + '.ts'],
                 paths_complete=False, aliases=[], sources=['test-table.md:1'], scope='One bounded seam',
                 owner_question=[], conditions=[], order=0)
    value.update(changes)
    return value


def comment(ident='T-1', number=100):
    return dict(id=number, html_url=f'https://github.com/test/repo/issues/1527#issuecomment-{number}',
                body=f'''TASK_CODE: {ident}
TASK_TITLE: Bounded implementation
BASE_BRANCH: main
STATUS: READY-NOW
EXPECTED_FILES (exact):
- `apps/api/src/{ident.lower()}.ts`

Done when / Threat model: preserve server authority.
SAFETY_CHECK: no hidden disclosure.
Verification: meaningful focused tests and required gates.
''')


class Snapshot:
    main = 'a' * 40
    def __init__(self):
        self.comments, self.files, self.prs, self.merged = [], {}, [], set()
        self.plan_pr_states = {}
        self.broken = False
    def matches(self, candidate):
        return [p for p in self.prs if any(pr_matches(p, {'id': c}) for c in [candidate['id'], *candidate['aliases']])]
    def dependency_merged(self, dep, lookup):
        return dep in self.merged
    def validate(self):
        if self.broken:
            raise ClosedError('GitHub observation changed')
    def plan_pr_state(self, number):
        if number not in self.plan_pr_states:
            raise ClosedError(f'GitHub PR #{number} observation unavailable')
        return self.plan_pr_states[number]


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tasks = Path(self.tmp.name)
        self.directory = self.tasks / 'conductor'
        self.directory.mkdir()
        self.config = load_config(ROOT)
        self.config['paths']['tasks'] = str(self.tasks)
        self.config['paths']['repository'] = str(self.tasks / 'owner-repo')
        self.config['safety']['queue_lock'] = str(self.tasks / 'feeder.queue.lock')
        import yaml
        (self.directory / 'playbook.yaml').write_text(yaml.safe_dump(self.config))
        self.snapshot = Snapshot()
        self.inventory = dict(free={'khalidWorks': 6, 'sknana': 4},
                              holds={'khalidWorks': '', 'sknana': ''},
                              active={'khalidWorks': [], 'sknana': []},
                              queues={'khalidWorks': [], 'sknana': []}, remote_fresh=True)
        self.write_rows([row()])
        for name in ('backlog.json', 'state.json', 'pr-states.json'):
            (self.directory / name).write_text(json.dumps({'sentinel': name}))
        (self.directory / 'ACTIONS.md').write_text('P0 and ROADMAP-LIVE sentinel\n')
        self.preserved = {p: p.read_bytes() for p in self.directory.iterdir() if p.name in
                          ('backlog.json', 'state.json', 'pr-states.json', 'ACTIONS.md')}

    def tearDown(self):
        for path, content in self.preserved.items():
            self.assertEqual(path.read_bytes(), content, path.name)
        self.tmp.cleanup()

    def write_rows(self, rows):
        (self.directory / 'plan_slices.json').write_text(json.dumps(rows))

    def run_feed(self, **kwargs):
        def observed(*_):
            inv = copy.deepcopy(self.inventory)
            for machine, filename in self.config['queues'].items():
                path = self.tasks / filename
                inv['queues'][machine] = path.read_text().split() if path.exists() else []
            return inv
        options = dict(snapshot_factory=lambda _: self.snapshot, inventory_fn=observed,
                       checker=lambda *_: '', scopes_fn=lambda *_: {})
        options.update(kwargs)
        return feed_cycle(self.directory, **options)

    def assert_no_queue(self):
        for filename in self.config['queues'].values():
            self.assertFalse((self.tasks / filename).exists())
        self.assertFalse((self.directory / 'plan_dispatched.json').exists())

    def test_dependency_cycle_waits_but_unrelated_work_proceeds(self):
        self.write_rows([row('T-1', deps=['T-2']), row('T-2', deps=['T-1']), row('T-3')])
        report = self.run_feed()
        self.assertIn('dependency cycle', report['waiting']['T-1'])
        self.assertEqual([q['id'] for q in report['queued']], ['T-3'])

    def test_open_pr_overlap_skips_to_independent_slice(self):
        self.snapshot.files = {42: ['apps/api/src/t-1.ts']}
        self.write_rows([row(), row('T-2')])
        report = self.run_feed()
        self.assertIn('open PR #42', report['waiting']['T-1'])
        self.assertEqual(report['queued'][0]['id'], 'T-2')

    def test_owner_hold_names_exact_question(self):
        self.write_rows([row(status='OWNER-HELD', owner_question=['Q-PAR'])])
        report = self.run_feed()
        self.assertEqual(report['waiting']['T-1'], 'OWNER-HELD: Q-PAR')
        self.assert_no_queue()

    def test_duplicate_dispatch_never_queues_phase_twice(self):
        first = self.run_feed()
        self.assertEqual(len(first['queued']), 1)
        second = self.run_feed()
        self.assertEqual(second['queued'], [])
        self.assertIn('already dispatched packet', second['waiting']['T-1'])
        self.assertEqual((self.tasks / 'feeder.queue').read_text(), 'plan-packet-t-1\n')

    def test_merged_and_open_matching_pr_are_never_relaunched(self):
        for merged in (None, '2026-10-31T00:00:00Z'):
            self.snapshot.prs = [dict(number=42, title='T-1: delivered', body='',
                                      head={'ref': 'codex/t-1'}, state='closed' if merged else 'open', merged_at=merged)]
            report = self.run_feed()
            self.assertIn('existing PR', report['waiting']['T-1'])
        self.assert_no_queue()

    def test_table_pr_open_merged_is_satisfied_and_not_queued(self):
        self.snapshot.plan_pr_states[1500] = 'MERGED'
        self.write_rows([row('T-PR', status='PR-OPEN', existing_pr=1500)])
        report = self.run_feed(dry=True)
        self.assertNotIn('T-PR', report['waiting'])
        self.assertEqual(report['next'], [])
        self.assertEqual(report['needs_claude'], [])

    def test_table_pr_open_closed_unmerged_waits_and_surfaces_needs_claude(self):
        self.snapshot.plan_pr_states[1530] = 'CLOSED_UNMERGED'
        self.write_rows([row('T-PR', status='PR-OPEN', existing_pr=1530)])
        report = self.run_feed(dry=True)
        self.assertEqual(report['waiting']['T-PR'], 'PR CLOSED UNMERGED #1530')
        self.assertEqual(report['needs_claude'], [
            {'id': 'T-PR', 'reason': 'PR CLOSED UNMERGED #1530'}])
        self.assertIn('NEEDS-CLAUDE T-PR: PR CLOSED UNMERGED #1530', render_report(report))

    def test_table_pr_open_still_open_waits(self):
        self.snapshot.plan_pr_states[1502] = 'OPEN'
        self.write_rows([row('T-PR', status='PR-OPEN', existing_pr=1502)])
        report = self.run_feed(dry=True)
        self.assertEqual(report['waiting']['T-PR'], 'PR OPEN #1502')
        self.assertEqual(report['needs_claude'], [])

    def test_table_pr_open_without_unique_live_match_waits_and_does_not_block_others(self):
        self.write_rows([row('T-PR', status='PR-OPEN'), row('T-2')])
        report = self.run_feed(dry=True)
        self.assertEqual(report['waiting']['T-PR'], 'PR status ambiguous: no unique live PR match')
        self.assertEqual([item['id'] for item in report['next']], ['T-2'])

    def test_table_pr_open_api_error_fails_closed(self):
        def api_error(_number):
            raise ClosedError('GitHub PR status unavailable')
        self.snapshot.plan_pr_state = api_error
        self.write_rows([row('T-PR', status='PR-OPEN', existing_pr=1500), row('T-2')])
        report = self.run_feed(dry=True)
        self.assertEqual(report['mode'], 'FAIL CLOSED')
        self.assertEqual(report['next'], [])
        self.assert_no_queue()

    def test_github_read_failure_cancels_all_candidates_and_preserves_plan(self):
        before = (self.directory / 'plan_slices.json').read_bytes()
        def unavailable(_):
            raise ClosedError('GitHub REST read failed')
        report = self.run_feed(snapshot_factory=unavailable)
        self.assertEqual(report['mode'], 'FAIL CLOSED')
        self.assertEqual(report['next'], [])
        self.assertEqual((self.directory / 'plan_slices.json').read_bytes(), before)
        self.assert_no_queue()

    def test_later_overlap_read_failure_cancels_earlier_clear_candidate(self):
        self.write_rows([row(), row('M-1', machine='sknana')])
        def check(_, candidate):
            if candidate['id'] == 'M-1':
                raise ClosedError('overlapcheck exit 2')
            return ''
        report = self.run_feed(checker=check)
        self.assertEqual(report['mode'], 'FAIL CLOSED')
        self.assert_no_queue()

    def test_changed_observation_cancels_all_writes(self):
        self.snapshot.broken = True
        self.assertEqual(self.run_feed()['mode'], 'FAIL CLOSED')
        self.assert_no_queue()

    def test_missing_or_corrupt_or_empty_plan_is_not_an_empty_plan(self):
        path = self.directory / 'plan_slices.json'
        for text in ('[]', '[', None):
            if text is None:
                path.unlink()
            else:
                path.write_text(text)
            report = self.run_feed()
            self.assertEqual(report['mode'], 'FAIL CLOSED')
            self.assert_no_queue()

    def test_packet_research_then_automatic_implementation(self):
        self.run_feed()
        task = (self.tasks / 'plan-packet-t-1.md').read_text()
        self.assertTrue(task.startswith('MODEL: terra\n'))
        self.assertIn('READ-ONLY ANALYSIS', task)
        self.assertIn('post it on #1527', task)
        self.assertIn(str(self.tasks / 'BRIEF.md'), task)
        (self.tasks / 'feeder.queue').unlink()
        self.snapshot.comments = [comment()]
        report = self.run_feed()
        self.assertEqual(report['queued'][0]['phase'], 'implementation')
        task = (self.tasks / 'plan-impl-t-1.md').read_text()
        self.assertIn('PACKET SCOPE AGREEMENT: https://github.com/', task)
        self.assertIn('SERENA FIRST', task)
        self.assertIn('Flutter/l10n churn', task)
        self.assertIn('DRAFT PR only', task)
        self.assertIn('no review request', task)
        saved = json.loads((self.directory / 'plan_slices.json').read_text())
        self.assertEqual(saved[0]['status'], 'READY-NOW')

    def test_a_ss_self_task_identities_skip_its_published_packet(self):
        from plan_tasks import task_text
        candidate = row('A-SS', aliases=['SEC04-SS'])
        packet = {'packet_ref': 'https://github.com/test/repo/issues/1527#issuecomment-78004',
                  'body': 'TASK_CODE: wave780-sec04-ss\nEXPECTED_FILES: `apps/api/src/a-ss.ts`'}
        text = task_text(self.config, candidate, 'khalidWorks', 'implementation', packet)
        command = next(line[4:] for line in text.splitlines()
                       if line.startswith('Run ') and 'overlapcheck.py' in line)
        argv = shlex.split(command)
        self_tasks = [argv[index + 1] for index, value in enumerate(argv[:-1])
                      if value == '--self-task']
        own_packet_comment = packet['body']

        # overlapcheck.py deliberately uses substring membership in the comment body.
        self.assertTrue(any(identity in own_packet_comment for identity in self_tasks),
                        'the generated task would treat its own TASK_CODE packet as a conflict')
        self.assertEqual(self_tasks, ['A-SS', 'SEC04-SS', 'wave780-sec04-ss', 'plan-impl-a-ss'])

    def test_complete_packet_does_not_release_unmerged_dependency(self):
        self.snapshot.comments = [comment()]
        self.write_rows([row(deps=['pr:21'])])
        self.assertIn('not MERGED', self.run_feed()['waiting']['T-1'])
        self.assert_no_queue()
        self.snapshot.merged.add('pr:21')
        self.assertEqual(self.run_feed()['queued'][0]['phase'], 'implementation')

    def test_max_one_per_machine_and_flutter_routes_to_remote(self):
        self.write_rows([row('M-1', machine='khalidWorks', paths=['apps/mobile/lib/a.dart']),
                         row(), row('T-2'), row('T-3')])
        report = self.run_feed()
        self.assertEqual([(q['id'], q['machine']) for q in report['queued']],
                         [('M-1', 'sknana'), ('T-1', 'khalidWorks')])

    def test_api_postgres_work_can_fill_remote_seat(self):
        self.inventory['free']['khalidWorks'] = 0
        self.write_rows([row(machine='khalidWorks', scope='Real PostgreSQL 18 proof')])
        self.assertEqual(self.run_feed()['queued'][0]['machine'], 'sknana')

    def test_zero_capacity_and_load_holds_never_queue(self):
        for machine in self.inventory['free']:
            self.inventory['free'][machine] = 0
        self.assertIn('no free', self.run_feed()['mode'])
        self.assert_no_queue()
        self.inventory['free'] = {'khalidWorks': 6, 'sknana': 4}
        self.inventory['holds'] = {'khalidWorks': '.loadhold', 'sknana': '.loadhold'}
        self.assertIn('unheld', self.run_feed()['mode'])
        self.assert_no_queue()

    def test_kill_switch_skips_observation_and_all_writes(self):
        (self.directory / 'plan_feed.off').touch()
        def no_read(_):
            self.fail('OFF loader must not observe GitHub')
        self.assertTrue(self.run_feed(snapshot_factory=no_read)['mode'].startswith('OFF'))
        self.assert_no_queue()

    def test_kill_switch_appearing_after_planning_prevents_handoff(self):
        def check(*_):
            (self.directory / 'plan_feed.off').touch()
            return ''
        self.assertTrue(self.run_feed(checker=check)['mode'].startswith('OFF'))
        self.assert_no_queue()

    def test_dry_run_shows_ten_without_mutating_persisted_files(self):
        self.write_rows([row(f'T-{n}', order=n) for n in range(15)])
        before = {p: p.read_bytes() for p in self.directory.glob('*.json')}
        report = self.run_feed(dry=True)
        self.assertEqual(len(report['next']), 10)
        self.assert_no_queue()
        for path, content in before.items():
            self.assertEqual(path.read_bytes(), content)

    def test_priority_and_four_design_prerequisites_first(self):
        self.write_rows([row('REST'), row('D', track='design'),
                         row('V', track='rules v1.4'), row('CHAIN', track='#780'),
                         row('WD2-V0', track='design', prerequisite_packet=True)])
        report = self.run_feed(dry=True)
        self.assertEqual([x['id'] for x in report['next']], ['CHAIN', 'V', 'WD2-V0', 'D', 'REST'])

    def test_running_path_overlap_is_a_hold(self):
        scopes = lambda *_: {'other': {'text': 'TASK other\n', 'paths': ['apps/api/src/t-1.ts']}}
        report = self.run_feed(scopes_fn=scopes)
        self.assertIn('running/queued', report['waiting']['T-1'])
        self.assert_no_queue()

    def test_reservation_survives_interruption_before_queue_and_resumes_once(self):
        from plan_tasks import task_text
        candidate = row()
        text = task_text(self.config, candidate, 'khalidWorks', 'packet')
        job = dict(task='plan-packet-t-1', machine='khalidWorks', paths=candidate['paths'],
                   at='2026-10-31T00:00:00Z', outcome='intent',
                   sha256=hashlib.sha256(text.encode()).hexdigest())
        (self.directory / 'plan_dispatched.json').write_text(json.dumps({'version': 1, 'slices': {'T-1': {'packet': job}}}))
        (self.tasks / 'plan-packet-t-1.md').write_text(text)
        self.assertEqual(len(self.run_feed()['queued']), 1)
        self.assertEqual(self.run_feed()['queued'], [])
        self.assertEqual((self.tasks / 'feeder.queue').read_text(), 'plan-packet-t-1\n')

    def test_lost_seat_at_final_capacity_check_does_not_queue(self):
        values = [copy.deepcopy(self.inventory), copy.deepcopy(self.inventory)]
        values[1]['free'] = {'khalidWorks': 0, 'sknana': 0}
        self.assertEqual(self.run_feed(inventory_fn=lambda *_: values.pop(0))['queued'], [])
        self.assert_no_queue()

    def test_dispatcher_cycle_automatically_invokes_loader_then_legacy_dispatch(self):
        import dispatcher
        calls = []
        def feed(directory):
            calls.append('feed')
            return {'mode': 'LIVE'}
        with patch('dispatcher.dispatch', side_effect=lambda *a, **k: calls.append('legacy') or 'EMPTY'):
            report, result = dispatcher.tick(self.directory, feed_fn=feed)
        self.assertEqual(calls, ['feed', 'legacy'])
        self.assertEqual(result, 'EMPTY')

    def test_write_failure_reports_completed_handoff_and_retains_remaining_intent(self):
        import plan_feed
        self.write_rows([row(), row('M-1', machine='sknana')])
        write = plan_feed.atomic_text
        count = []
        def fail_second_queue(path, text):
            count.append(str(path))
            if len(count) == 2:
                raise OSError('injected queue write failure')
            return write(path, text)
        with patch('plan_feed.atomic_text', side_effect=fail_second_queue):
            report = self.run_feed()
        self.assertEqual(report['mode'], 'FAIL CLOSED')
        self.assertEqual(len(report['queued']), 1)
        state = json.loads((self.directory / 'plan_dispatched.json').read_text())
        self.assertEqual(state['slices']['T-1']['packet']['outcome'], 'intent')
        self.assertEqual(self.run_feed()['queued'][0]['id'], 'T-1')


class ObservationTests(unittest.TestCase):
    def test_overlap_exit_2_and_3_and_clear(self):
        config = load_config(ROOT)
        for code, output, expected in [(3, 'CONFLICT', 'conflict'), (0, 'RESULT: CLEAR', '')]:
            with patch('plan_observe.subprocess.run', return_value=SimpleNamespace(returncode=code, stdout=output)):
                self.assertIn(expected, overlap_check(config, row()))
        with patch('plan_observe.subprocess.run', return_value=SimpleNamespace(returncode=2, stdout='')):
            with self.assertRaises(ClosedError):
                overlap_check(config, row())

    def test_rest_merged_flag_requires_main_ancestry(self):
        snapshot = RestSnapshot.__new__(RestSnapshot)
        snapshot.prefix, snapshot.main, snapshot.checked = 'repos/test/repo', 'a' * 40, {}
        snapshot.by_number = {21: dict(number=21, merged_at='now', merge_commit_sha='b' * 40)}
        calls = []
        snapshot.api = SimpleNamespace(get=lambda path: calls.append(path) or {'status': 'ahead'})
        self.assertTrue(snapshot.merged_pr(21))
        self.assertIn('/compare/' + 'b' * 40 + '...' + 'a' * 40, calls[0])
        snapshot.checked = {}
        snapshot.api.get = lambda _: {'status': 'diverged'}
        self.assertFalse(snapshot.merged_pr(21))
        snapshot.checked = {}
        snapshot.by_number[21]['merged_at'] = None
        self.assertFalse(snapshot.merged_pr(21))

    def test_rest_failure_and_malformed_ancestry_fail_closed(self):
        snapshot = RestSnapshot.__new__(RestSnapshot)
        snapshot.prefix, snapshot.main, snapshot.checked = 'repos/test/repo', 'a' * 40, {}
        snapshot.by_number = {21: dict(number=21, merged_at='now', merge_commit_sha='b' * 40)}
        snapshot.api = SimpleNamespace(get=lambda _: {})
        with self.assertRaises(ClosedError):
            snapshot.merged_pr(21)

    def test_plan_pr_state_uses_live_open_closed_and_merge_ancestry(self):
        snapshot = RestSnapshot.__new__(RestSnapshot)
        snapshot.prefix, snapshot.main, snapshot.checked = 'repos/test/repo', 'a' * 40, {}
        snapshot.by_number = {
            20: dict(number=20, state='open', merged_at=None),
            21: dict(number=21, state='closed', merged_at=None),
            22: dict(number=22, state='closed', merged_at='now', merge_commit_sha='b' * 40),
        }
        snapshot.api = SimpleNamespace(get=lambda path: {'status': 'ahead'})
        self.assertEqual(snapshot.plan_pr_state(20), 'OPEN')
        self.assertEqual(snapshot.plan_pr_state(21), 'CLOSED_UNMERGED')
        self.assertEqual(snapshot.plan_pr_state(22), 'MERGED')
        with self.assertRaises(ClosedError):
            snapshot.plan_pr_state(23)
        with self.assertRaises(ClosedError):
            snapshot.plan_pr_state(0)

    def test_plain_remote_task_names_match_supervise_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(ROOT)
            config['paths']['tasks'] = tmp
            hb = Path(tmp) / 'sknana.heartbeat'
            hb.write_text('RUNNING: remote-one remote-two\nLOAD: 4.2 MEM_GB: 7\n')
            now = stamp()
            with patch.dict('sys.modules', {'psutil': SimpleNamespace(process_iter=lambda: [])}):
                result = capacity(config, now)
                self.assertEqual(result['active']['sknana'], ['remote-one', 'remote-two'])
                self.assertEqual(result['free'], {'khalidWorks': 4, 'sknana': 2})
                os.utime(hb, (now.timestamp() - 301,) * 2)
                self.assertEqual(capacity(config, now)['free']['sknana'], 0)

    def test_only_complete_packet_paths_are_admitted(self):
        body = comment()['body']
        self.assertTrue(complete_packet(body))
        self.assertFalse(complete_packet(body.replace('SAFETY_CHECK:', 'NOTE:')))
        self.assertEqual(expected_paths(body + '\nRun `scripts/unrelated.mjs`'), ['apps/api/src/t-1.ts'])
        self.assertIn('T-1', packet_index([comment()]))

    def test_rest_scope_index_preserves_exact_matching_and_ignores_next_task_mentions(self):
        prs = [dict(number=1, state='closed', title='LR-026B: different slice', body='NEXT_TASK: LR-026',
                    head={'sha': 'b' * 40, 'ref': 'codex/other'}),
               dict(number=2, state='closed', title='Unrelated title', body='TASK_CODE: LR-026',
                    head={'sha': 'c' * 40, 'ref': 'codex/other'}),
               dict(number=3, state='closed', title='V14 API 09 B CORE: adapter', body='',
                    head={'sha': 'd' * 40, 'ref': 'codex/core'})]
        class API:
            def get(self, path):
                return {'object': {'sha': 'a' * 40}}
            def items(self, path):
                return prs if '/pulls?' in path else []
        snapshot = RestSnapshot({'repo': 'test/repo'}, api=API())
        for code in ('LR-026', 'LR-026B', 'V14-API-09B-CORE', 'MISSING'):
            expected = [p for p in prs if pr_matches(p, {'id': code})]
            self.assertEqual(snapshot.matches({'id': code}), expected)


if __name__ == '__main__':
    unittest.main()
