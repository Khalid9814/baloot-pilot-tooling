"""Publication gates, source binding, spillover, and owner reporting."""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(ROOT))
from common import ClosedError, lock
from conductor import load_config
from owner_decisions import owner_actions
from pr_state import classify
from roadmap_publish import LIMIT, RoadmapWriter, existing_tables, publication_plan
from roadmap_view import declared_dependencies, render_roadmap, waiting_on
import roadmap_live

NOW = '2026-10-31T11:00:00Z'
REPO = 'Khalid9814/baloot-platform'


class FakeAPI:
    repo = REPO
    prefix = 'repos/' + REPO

    def __init__(self):
        pr = json.loads((ROOT / 'tests/fixtures/pr.json').read_text())
        self.snapshot = dict(open_prs=[pr], all_prs=[pr], merged=[], pins={'gate': 15368},
                             supervisor_comments=[], quota={'remaining': 1000})
        self.calls, self.collected, self.comments = [], 0, []
        self.body, self.failure, self.changed = 'previous body', False, False

    def collect(self):
        self.collected += 1
        if self.failure:
            raise ClosedError('fixture outage')
        return copy.deepcopy(self.snapshot)

    def items(self, endpoint):
        opened = copy.deepcopy(self.snapshot['open_prs'])
        if self.changed:
            opened[0]['head']['sha'] = 'b' * 40
        return opened

    def confirm_head(self, number, sha):
        if self.changed:
            raise ClosedError('fixture head changed')

    def _run(self, args, stage, data=None):
        self.calls.append(args)
        method, endpoint = args[1:3]
        body = json.loads(data)['body'] if data is not None else None
        if endpoint.endswith('/issues/1527'):
            self.body = body
            return dict(number=1527, body=body)
        if method == 'POST':
            comment = dict(id=900 + len(self.comments), body=body, pin=None, tracker_issue=1527,
                           user={'login': 'Khalid9814'}, issue_url=f'https://api.github.com/repos/{REPO}/issues/1527')
            self.comments.append(comment)
            return copy.deepcopy(comment)
        ident = int(endpoint.split('/')[-2 if method in ('PUT', 'DELETE') else -1])
        comment = next(c for c in self.comments if c['id'] == ident)
        if method == 'PUT':
            comment['pin'] = {'pinned_at': NOW}
        elif method == 'DELETE':
            comment['pin'] = None
            return None
        else:
            comment['body'] = body
        return copy.deepcopy(comment)


class RefreshTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.config = load_config(ROOT)
        self.config['paths']['tasks'] = str(self.directory)
        self.api = FakeAPI()
        self.state = self.directory / 'roadmap_live.json'
        self.state.write_text(json.dumps({'issue': 1527, 'seed': {'keep': True}}))

    def tearDown(self):
        self.tmp.cleanup()

    def refresh(self, **kwargs):
        return roadmap_live.refresh_safely(self.directory, config=self.config, reader=self.api,
                                          rows=[], owners=[], now=kwargs.pop('now', NOW), **kwargs)

    def test_success_throttles_standalone_and_cycle_at_exact_ten_minute_boundary(self):
        self.assertIn('UPDATED', self.refresh())
        self.assertIn('THROTTLED', self.refresh(now='2026-10-31T11:09:59Z'))
        self.assertEqual(self.api.collected, 1)
        self.assertIn('UPDATED', self.refresh(now='2026-10-31T11:10:00Z'))
        self.assertEqual(len(self.api.calls), 2)
        self.assertEqual(json.loads(self.state.read_text())['seed'], {'keep': True})

    def test_read_failure_never_replaces_body_or_retries_inside_interval(self):
        self.api.failure = True
        self.assertIn('FAIL CLOSED', self.refresh())
        self.assertEqual(self.api.body, 'previous body')
        self.assertEqual(self.api.calls, [])
        self.assertIn('THROTTLED', self.refresh(now='2026-10-31T11:05:00Z'))
        self.assertEqual(self.api.collected, 1)
        self.assertNotIn('last_success_at', json.loads(self.state.read_text()))

    def test_dry_run_does_not_change_rate_state_or_publish(self):
        before = self.state.read_bytes()
        self.assertIn('DRY', self.refresh(dry=True))
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(self.api.calls, [])
        self.assertFalse((self.directory / 'roadmap_live.body.md').exists())

    def test_invalid_dispositions_wrong_issue_and_changed_head_fail_closed(self):
        (self.directory / 'dispositions.json').write_text('broken')
        self.assertIn('FAIL CLOSED', self.refresh())
        (self.directory / 'dispositions.json').unlink()
        self.api.changed = True
        self.assertIn('FAIL CLOSED', self.refresh(now='2026-10-31T11:10:00Z'))
        self.state.write_text('{"issue":929}')
        self.assertIn('FAIL CLOSED', self.refresh(now='2026-10-31T11:20:00Z'))
        self.assertEqual(self.api.calls, [])

    def test_lock_and_pause_prevent_publication(self):
        before = self.state.read_bytes()
        with lock(self.directory / 'roadmap_live.lock'):
            self.assertIn('FAIL CLOSED', self.refresh())
        (self.directory / 'PAUSE').touch()
        self.assertIn('PAUSED', self.refresh())
        self.assertEqual(self.state.read_bytes(), before)
        self.assertEqual(self.api.collected, 0)

    def test_unbounded_core_and_mismatched_status_prevent_all_writes(self):
        with patch('roadmap_live.render_roadmap', return_value=('x' * (LIMIT + 1), [])):
            self.assertIn('FAIL CLOSED', self.refresh())
        statuses = {'42': classify(self.api.snapshot['open_prs'][0], {'gate': 15368}, self.config, NOW)}
        statuses['42']['head'] = 'b' * 40
        self.assertIn('FAIL CLOSED', self.refresh(now='2026-10-31T11:10:00Z', statuses=statuses))
        self.assertEqual(self.api.calls, [])

    def test_ambiguous_patch_counts_attempt_without_claiming_success(self):
        def failed(*args):
            raise ClosedError('ambiguous PATCH')
        self.api._run = failed
        self.assertIn('FAIL CLOSED', self.refresh())
        self.assertIn('THROTTLED', self.refresh(now='2026-10-31T11:09:00Z'))
        self.assertNotIn('last_success_at', json.loads(self.state.read_text()))


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.config, self.api = load_config(ROOT), FakeAPI()
        self.snapshot = self.api.snapshot
        self.pr = self.snapshot['open_prs'][0]
        self.status = classify(self.pr, self.snapshot['pins'], self.config, NOW)

    def row(self, ident, track='rest', deps=None):
        return dict(id=ident, title=ident, status='OWNER-DECISION', owner_decision='Y: choose ' + ident,
                    scope='', priority=3, track=track, deps=deps or [], snapshot_at='2026-10-31T08:00:00Z')

    def test_states_heads_dependencies_priority_and_riyadh_hours_are_visible(self):
        self.pr['title'] = 'TASK-42 feature'
        rows = [self.row('TASK-42', '#780', ['pr:1506']), self.row('RULE-1', 'rules v1.4'),
                self.row('DESIGN-1', 'design'), self.row('OTHER-1')]
        self.snapshot['merged'] = [dict(number=n, merged_at=at) for n, at in
                                   [(1, '2026-10-30T20:59:59Z'), (2, '2026-10-30T21:00:00Z'), (3, '2026-10-31T10:59:59Z')]]
        core, tables = render_roadmap(rows, self.snapshot, {'42': self.status}, [], self.config, NOW)
        self.assertIn(self.status['state'], core)
        self.assertIn('`' + self.status['head'][:8] + '`', core)
        self.assertIn('#1506', core)
        self.assertIn('| 00:00–00:59 | 1 | #2 |', core)
        self.assertIn('| 13:00–13:59 | 1 | #3 |', core)
        self.assertNotIn('| #1 |', core)
        self.assertEqual([tr for tr, _ in tables], ['#780', 'rules v1.4', 'design', 'rest'])
        self.snapshot['all_prs'].append(dict(number=1506, merged_at=NOW))
        self.assertNotIn('#1506', waiting_on(self.pr, self.status, rows, self.snapshot))

    def test_answered_seed_and_owner_comment_decisions_are_hidden_but_new_requests_reopen(self):
        rows = [self.row(ident) for ident in ['SEED-1', 'LR-118', 'LR-098', 'LR-082', 'LR-031', 'R207-01', 'OPEN-1']]
        records = {'SEED-1': dict(at=NOW, by='seed', note='already answered')}
        comment = dict(id=153, created_at='2026-10-31T10:00:00Z', tracker_issue=1527,
                       user={'login': 'Khalid9814'}, body='**OWNER DECISIONS:**\n'
                       '1. **LR-118 — KEEP:** chosen.\n'
                       '2. **LR-098/082/031:** decisions were already made and recorded.\n'
                       '3. R207 replacement slices are NOT launched.\n')
        decisions = owner_actions(rows, self.config, records, [comment])
        self.assertEqual([a['id'] for a in decisions], ['owner-OPEN-1'])
        self.assertEqual(records['SEED-1']['by'], 'seed')
        for change in ({'user': {'login': 'outsider'}}, {'created_at': '2026-10-31T07:59:59Z'},
                       {'body': '**OWNER DECISIONS:** LR-118 — APPROVED?'},
                       {'body': '**OWNER DECISIONS:**\nLR-118: once approved, proceed.'},
                       {'body': '**OWNER DECISIONS:**\nLR-118: no decisions were already made and recorded.'},
                       {'body': '**OWNER DECISIONS:**\nلم يقل نعم on LR-118: awaits a choice.'},
                       {'body': '**OWNER DECISIONS:**\nOPEN-1 — APPROVED: LR-118 still awaits a choice.'}):
            self.assertIn('owner-LR-118', [a['id'] for a in owner_actions(rows, self.config, records, [{**comment, **change}])])
        rows[1]['snapshot_at'] = '2026-10-31T10:01:00Z'
        self.assertIn('owner-LR-118', [a['id'] for a in owner_actions(rows, self.config, records, [comment])])

    def test_recorded_arabic_answers_close_only_the_explicit_targets(self):
        rows = [self.row(ident) for ident in ['LR-018', 'LR-215', 'LR-132', 'LR-134', 'OPEN-1']]
        comment = dict(id=1, created_at=NOW, user={'login': 'Khalid9814'}, body='**OWNER DECISIONS:**\n'
                       '3. **LR-018 / LR-215 — «شغله» (run it):** exact workflow scope approved.\n'
                       '8. **«نعم»** on LR-132/LR-134: verified support and revised terms.\n')
        self.assertEqual([a['id'] for a in owner_actions(rows, self.config, {}, [comment])], ['owner-OPEN-1'])

    def test_reserved_actions_are_excluded_and_same_owner_question_deduplicates(self):
        owners = [dict(kind=kind, priority=0, id=str(i), what='scope ' + str(i), next=question)
                  for i, (kind, question) in enumerate([('decision', 'choose'), ('decision', 'choose'), ('reserved', 'production')])]
        core, _ = render_roadmap([], self.snapshot, {'42': self.status}, owners, self.config, NOW)
        block = core.split('## يحتاج المالك الآن')[1].split('## PRs')[0]
        self.assertTrue(block.startswith(' (1)'))
        self.assertIn('scope 0, scope 1', block)
        self.assertNotIn('production', block)

    def test_dependencies_use_latest_trusted_owner_order_and_explicit_fields_only(self):
        self.pr['body'] = 'Refs #780\nNEXT_TASK: #777\nDepends on: #123 and #124\n'
        self.assertEqual(declared_dependencies(self.pr, self.snapshot, 'Khalid9814'), ['#123', '#124'])
        comment = dict(id=1, created_at=NOW, user={'login': 'Khalid9814'},
                       body='**OWNER DECISIONS:** #42 merges after #1506 and #1290 (normal sync).')
        self.snapshot['supervisor_comments'] = [comment, {**comment, 'body': '**OWNER DECISION:** #42 merges after #1000.'}]
        self.snapshot['all_prs'].append(dict(number=1506, merged_at=NOW))
        self.assertEqual(declared_dependencies(self.pr, self.snapshot, 'Khalid9814'), ['#1290'])
        self.snapshot['supervisor_comments'] = [{**comment, 'user': {'login': 'outsider'}}]
        self.assertEqual(declared_dependencies(self.pr, self.snapshot, 'Khalid9814'), ['#123', '#124'])

    def test_overflow_tables_are_pinned_and_updated_in_place_without_losing_rows(self):
        table = '### track\n\n| id |\n|---|\n' + '\n'.join(f'| row-{i} ' + 'x' * 100 + ' |' for i in range(700))
        assemble, comments = publication_plan('core', [('track', table)], {}, REPO)
        writer = RoadmapWriter(self.api)
        body = writer.publish(assemble, comments, {})
        self.assertLessEqual(len(body), LIMIT)
        self.assertIn('issuecomment-', body)
        self.assertIn('row-0 ', ''.join(c['body'] for c in self.api.comments))
        self.assertIn('row-699 ', ''.join(c['body'] for c in self.api.comments))
        self.assertTrue(all(c['pin'] and len(c['body']) <= LIMIT for c in self.api.comments))
        before = len(self.api.comments)
        existing = existing_tables(self.api.comments, 'Khalid9814', REPO)
        assemble, comments = publication_plan('core', [('track', table.replace('row-1 ', 'changed-1 '))], existing, REPO)
        writer.publish(assemble, comments, existing)
        self.assertEqual(len(self.api.comments), before)
        self.assertIn('changed-1 ', ''.join(c['body'] for c in self.api.comments))
        self.assertEqual(sum(args[1] == 'POST' for args in self.api.calls), before)
        existing = existing_tables(self.api.comments, 'Khalid9814', REPO)
        assemble, comments = publication_plan('core', [('track', '### track\n\n| id |\n|---|\n| current |')], existing, REPO)
        writer.publish(assemble, comments, existing)
        self.assertEqual(sum(bool(c['pin']) for c in self.api.comments), 1)
        self.assertNotIn('row-699 ', ''.join(c['body'] for c in self.api.comments))

    def test_untrusted_or_duplicate_generated_table_markers_fail_closed(self):
        comment = dict(id=1, body='<!-- roadmap-live:track x part=0 -->\ntable', tracker_issue=1527,
                       user={'login': 'outsider'}, issue_url=f'https://api.github.com/repos/{REPO}/issues/1527')
        with self.assertRaises(ClosedError):
            existing_tables([comment], 'Khalid9814', REPO)
        comment['user']['login'] = 'Khalid9814'
        with self.assertRaises(ClosedError):
            existing_tables([comment, {**comment, 'id': 2}], 'Khalid9814', REPO)


if __name__ == '__main__':
    unittest.main()
