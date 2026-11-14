"""A rebuilt ledger must retain verified evidence and use current PR facts."""
import contextlib
import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))
sys.path.insert(0, str(ROOT))
from backlog import admission, read_backlog
from common import ClosedError, atomic_json, atomic_text
from conductor import cycle, load_config
from roadmap_view import render_roadmap

NOW = '2026-11-01T11:00:00Z'
URL = 'https://github.com/Khalid9814/baloot-platform/pull/21'


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':')).encode()).hexdigest()


class PersistTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tasks = Path(self.tmp.name)
        self.directory = self.tasks / 'conductor'
        self.directory.mkdir()
        self.config = load_config(ROOT)
        self.config['paths']['tasks'] = str(self.tasks)
        self.config['plans'] = [{'file': 'plan.md', 'optional': False}]
        self.config['safety']['queue_lock'] = str(self.tasks / 'queue.lock')
        atomic_text(self.directory / 'playbook.yaml', yaml.safe_dump(self.config))
        self.plan = self.tasks / 'plan.md'
        atomic_text(self.plan, '| ID | title | paths touched | machine | model tier | review risk | depends-on | owner-decision-needed | status |\n'
                    '|---|---|---|---|---|---|---|---|---|\n'
                    '| T-2 | Item | `apps/api/a.ts` | khalidWorks | sol | high | #21 | N | READY_AFTER |\n')
        self.overlay = {'version': 1, 'rows': {}}
        self.write_overlay()
        self.base = read_backlog(self.config)[0]
        self.pr = {'number': 21, 'title': 'Other implementation', 'head': {'ref': 'other', 'sha': 'b' * 40},
                   'body': '', 'state': 'closed', 'merged_at': '2026-11-01T10:00:00Z',
                   'merge_commit_sha': 'a' * 40, 'html_url': URL}
        self.snapshot = {'open_prs': [], 'all_prs': [self.pr], 'merged': [self.pr],
                         'pins': {}, 'supervisor_comments': []}
        self.inventory = {'running': {}, 'free': {'khalidWorks': 0, 'sknana': 0},
                          'active': {'khalidWorks': [], 'sknana': []},
                          'queues': {'khalidWorks': [], 'sknana': []}, 'remote_fresh': True}

    def tearDown(self):
        self.tmp.cleanup()

    def write_overlay(self):
        atomic_json(self.directory / 'backlog.overrides.json', self.overlay)

    def correction(self, **fields):
        self.overlay['rows'][self.base['id']] = {'source_sha256': fingerprint(self.base),
            'verified_at': NOW, 'evidence': [{'url': URL, 'sha': 'a' * 40}],
            'fields': fields, 'named_prs': []}
        self.write_overlay()
        return self.overlay['rows'][self.base['id']]

    def run_cycle(self, **kwargs):
        fixture = self
        class API:
            def collect(self):
                return copy.deepcopy(fixture.snapshot)
        with contextlib.redirect_stdout(io.StringIO()):
            return cycle(self.directory, github=API(), now=NOW,
                         inventory_fn=lambda *_: copy.deepcopy(self.inventory),
                         signals_fn=lambda *a, **k: [], **kwargs)

    def test_two_normal_rebuilds_keep_corrections_and_publish_the_same_rows(self):
        entry = self.correction(status='ALREADY-DONE', track='design', deps=['pr:21 merged'],
                                admission='Reviewed completion ' + URL)
        entry['named_prs'] = [{'number': 21, 'merge_sha': 'a' * 40}]
        self.write_overlay()
        published = []
        for _ in range(2):
            # The cache is disposable; every cycle must reapply the evidence.
            atomic_json(self.directory / 'backlog.json', [self.base])
            self.assertEqual(self.run_cycle(roadmap_fn=lambda d, **k: published.append(k['rows'])), 0)
            row = json.loads((self.directory / 'backlog.json').read_text())[0]
            self.assertEqual((row['status'], row['track'], row['deps']), ('ALREADY-DONE', 'design', []))
            self.assertIn('Reviewed completion', row['verification']['fields']['admission'])
            self.assertEqual(published[-1], [row])
        self.assertEqual(published[0], published[1])
        self.assertFalse((self.tasks / 'feeder.queue').exists())

    def test_changed_source_fails_closed_and_preserves_last_good_cache(self):
        self.correction(status='HELD', admission='Verified hold')
        atomic_json(self.directory / 'backlog.json', [{'last': 'good'}])
        before = (self.directory / 'backlog.json').read_bytes()
        atomic_text(self.plan, self.plan.read_text().replace('| Item |', '| Changed scope |'))
        published = []
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: published.append(k)), 2)
        self.assertEqual((self.directory / 'backlog.json').read_bytes(), before)
        self.assertEqual(published, [])

    def test_unknown_row_invalid_field_missing_evidence_and_missing_file_fail_closed(self):
        for mutation in ('unknown', 'paths', 'evidence', 'version'):
            with self.subTest(mutation=mutation):
                entry = self.correction(status='HELD')
                if mutation == 'unknown':
                    self.overlay['rows']['REMOVED'] = self.overlay['rows'].pop('T-2')
                elif mutation == 'paths':
                    entry['fields']['paths'] = ['apps/api/unsafe.ts']
                elif mutation == 'evidence':
                    entry['evidence'] = []
                else:
                    self.overlay['version'] = 99
                self.write_overlay()
                with self.assertRaises(ClosedError):
                    read_backlog(self.config)
                self.overlay = {'version': 1, 'rows': {}}
        (self.directory / 'backlog.overrides.json').unlink()
        with self.assertRaises(ClosedError):
            read_backlog(self.config)

    def test_named_pr_not_dependency_or_foundation_establishes_completion(self):
        entry = self.correction(status='WIP', deps=['pr:21'], admission='Implementation open')
        entry['named_prs'] = [{'number': 21}]
        self.write_overlay()
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        row = json.loads((self.directory / 'backlog.json').read_text())[0]
        self.assertEqual((row['status'], row['deps']), ('ALREADY-DONE', []))
        # A dependency being merged must never mean this row is complete.
        self.overlay['rows'] = {}
        self.write_overlay()
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        row = json.loads((self.directory / 'backlog.json').read_text())[0]
        self.assertEqual((row['status'], row['deps']), ('READY_AFTER', []))

    def test_closed_unmerged_and_changed_merge_sha_do_not_preserve_false_done(self):
        entry = self.correction(status='ALREADY-DONE', admission='Verified merge')
        entry['named_prs'] = [{'number': 21, 'merge_sha': 'a' * 40}]
        self.write_overlay()
        for mutation in ('closed', 'sha', 'missing'):
            with self.subTest(mutation=mutation):
                original = copy.deepcopy(self.snapshot)
                if mutation == 'closed':
                    self.snapshot['all_prs'][0]['merged_at'] = None
                elif mutation == 'sha':
                    self.snapshot['all_prs'][0]['merge_commit_sha'] = 'c' * 40
                else:
                    self.snapshot['all_prs'] = []
                atomic_json(self.directory / 'backlog.json', [{'last': 'good'}])
                self.assertEqual(self.run_cycle(), 2)
                self.assertEqual(json.loads((self.directory / 'backlog.json').read_text()), [{'last': 'good'}])
                self.snapshot = original

    def test_annotated_dependency_is_checked_against_github_not_its_text(self):
        row = copy.deepcopy(self.base)
        row['deps'] = ['pr:21 merged']
        self.assertEqual(admission(row, {21}, [self.pr], {}, {}, self.config), '')
        self.assertIn('not MERGED', admission(row, set(), [], {}, {}, self.config))

    def test_renderer_fallback_uses_live_pr_facts_and_is_pure(self):
        row = copy.deepcopy(self.base)
        row['raw_disposition'] = 'WIP #21'
        row['status'] = 'WIP'
        before = copy.deepcopy(row)
        core, tables = render_roadmap([row], self.snapshot, {}, [], self.config, NOW)
        self.assertIn('ALREADY-DONE=1', core)
        self.assertIn('ALREADY-DONE', tables[0][1])
        self.assertEqual(row, before)

    def test_owner_rows_and_retired_plans_are_untouched_by_pr_facts(self):
        for status in ('OWNER-DECISION', 'OWNER-RESERVED', 'DUPLICATE'):
            row = copy.deepcopy(self.base)
            row.update(status=status, raw_disposition='WIP #21')
            core, tables = render_roadmap([row], self.snapshot, {}, [], self.config, NOW)
            self.assertIn(status + '=1', core)
            self.assertIn('pr:21', tables[0][1])

    def test_finished_task_follows_its_new_pr_but_not_an_old_foundation(self):
        entry = self.correction(status='WIP', admission='Running verified task')
        entry['active_tasks'] = [{'machine': 'khalidWorks', 'task': 'impl-t-2',
                                  'started_at': '2026-11-01T10:30:00Z'}]
        self.write_overlay()
        self.pr.update(title='T-2 implementation', created_at='2026-11-01T10:45:00Z',
                       state='open', merged_at=None)
        self.snapshot['open_prs'] = []  # No review classifications needed by this fixture.
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        self.assertEqual(json.loads((self.directory / 'backlog.json').read_text())[0]['status'], 'WIP')
        self.pr.update(state='closed', merged_at='2026-11-01T11:10:00Z')
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        self.assertEqual(json.loads((self.directory / 'backlog.json').read_text())[0]['status'], 'ALREADY-DONE')
        self.pr['created_at'] = '2026-10-30T00:00:00Z'
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        self.assertEqual(json.loads((self.directory / 'backlog.json').read_text())[0]['status'], 'HELD')

    def test_removed_overlay_entry_and_duplicate_json_keys_are_rejected(self):
        self.correction(status='HELD')
        self.overlay['source'] = {'expected_rows': 1}
        self.overlay['rows'] = {}
        self.write_overlay()
        with self.assertRaises(ClosedError):
            read_backlog(self.config)
        atomic_text(self.directory / 'backlog.overrides.json', '{"version":1,"rows":{},"rows":{}}')
        with self.assertRaises(ClosedError):
            read_backlog(self.config)

    def test_malformed_metadata_never_escapes_the_fail_closed_boundary(self):
        for field, value in (('verified_at', None), ('verified_at', '2099-01-01T00:00:00Z'),
                             ('evidence', [{'url': None}]), ('evidence', [{'url': URL, 'sha': 'bad'}]),
                             ('named_prs', [{'number': []}]), ('active_tasks', [{'machine': [], 'task': None}])):
            with self.subTest(field=field):
                entry = self.correction(status='HELD')
                entry[field] = value
                self.write_overlay()
                with self.assertRaises(ClosedError):
                    read_backlog(self.config)
        self.overlay['source'] = []
        self.write_overlay()
        with self.assertRaises(ClosedError):
            read_backlog(self.config)

    def test_standalone_refresh_rebuilds_and_reapplies_the_same_evidence(self):
        from roadmap_live import refresh
        entry = self.correction(status='ALREADY-DONE', deps=['pr:21 merged'], admission='Reviewed merge')
        entry['named_prs'] = [{'number': 21, 'merge_sha': 'a' * 40}]
        self.write_overlay()
        atomic_json(self.directory / 'roadmap_live.json', {'issue': 1527})
        fixture = self
        class API:
            def collect(self):
                return copy.deepcopy(fixture.snapshot)
        body = refresh(self.directory, config=self.config, reader=API(), dry=True, now=NOW)
        self.assertIn('| T-2 | Item | ALREADY-DONE |  |', body)
        self.assertFalse((self.directory / 'backlog.json').exists())

    def test_owner_holds_require_explicit_resolution_and_reserved_cannot_be_cleared(self):
        for status in ('OWNER-DECISION', 'OWNER-RESERVED'):
            self.overlay['rows'] = {}
            self.write_overlay()
            atomic_text(self.plan, self.plan.read_text().replace('| READY_AFTER |', '| ' + status + ' |')
                        .replace('| OWNER-DECISION |', '| ' + status + ' |'))
            self.base = read_backlog(self.config)[0]
            entry = self.correction(status='HELD')
            with self.assertRaises(ClosedError):
                read_backlog(self.config)
            resolution = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-123'
            entry['owner_resolution_url'] = resolution
            entry['evidence'].append({'url': resolution})
            self.write_overlay()
            if status == 'OWNER-RESERVED':
                with self.assertRaises(ClosedError):
                    read_backlog(self.config)
            else:
                self.assertEqual(read_backlog(self.config)[0]['status'], 'HELD')

    def test_done_override_requires_pinned_merge_evidence(self):
        self.correction(status='ALREADY-DONE')
        with self.assertRaises(ClosedError):
            read_backlog(self.config)

    def test_render_of_cycle_rows_preserves_fresh_task_observation(self):
        entry = self.correction(status='WIP', admission='Running verified task')
        entry['active_tasks'] = [{'machine': 'khalidWorks', 'task': 'impl-t-2'}]
        self.write_overlay()
        self.inventory['active']['khalidWorks'] = ['impl-t-2']
        published = []
        def publish(directory, **kwargs):
            core, _ = render_roadmap(kwargs['rows'], kwargs['snapshot'], {}, [], self.config, NOW)
            published.append(core)
            return ''
        self.assertEqual(self.run_cycle(roadmap_fn=publish), 0)
        self.assertIn('WIP=1', published[0])

    def test_wip_task_evidence_expires_when_task_finishes(self):
        entry = self.correction(status='WIP', admission='Running verified task')
        entry['active_tasks'] = [{'machine': 'khalidWorks', 'task': 'impl-t-2'}]
        self.write_overlay()
        self.inventory['active']['khalidWorks'] = ['impl-t-2']
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        self.assertEqual(json.loads((self.directory / 'backlog.json').read_text())[0]['status'], 'WIP')
        self.inventory['active']['khalidWorks'] = []
        self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
        row = json.loads((self.directory / 'backlog.json').read_text())[0]
        self.assertEqual(row['status'], 'HELD')
        self.assertIn('no longer active', row['admission'])


    def partial_correction(self, status='HELD'):
        entry = self.correction(status=status, completion='partial',
            remaining_scope='Wire server-authored reveal, durable publication and deadline.',
            deps=['unresolved:Q-LAY owner decision and durable writer design'],
            admission='Partial core; waiting on Q-LAY and durable writer design')
        entry['evidence'] = [{'url': self.pr['html_url'], 'sha': self.pr['merge_commit_sha']},
            {'url': 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6559070732'}]
        entry['active_tasks'] = [{'machine': 'khalidWorks', 'task': 'impl-core',
                                  'started_at': '2026-11-01T10:30:00Z'}]
        self.overlay['completion_reviews'] = {self.base['id']: {
            'verified_at': NOW, 'evidence_urls': [fact['url'] for fact in entry['evidence']]}}
        self.overlay['source'] = {'expected_rows': 1, 'expected_completion_reviews': 1}
        self.write_overlay()
        return entry

    def test_api09b_partial_merge_survives_rebuild_and_blocks_both_dependents(self):
        atomic_text(self.plan,
            '| # | ID / TASK_CODE | title | paths touched | machine | model tier | review risk | depends on (new #; external @) | owner-decision-needed | status |\n'
            '|---|---|---|---|---|---|---|---|---|---|\n'
            '| 1 | API09B | Lay and reveal | `apps/api/a.ts` | khalidWorks | sol | high | — | N | WIP |\n'
            '| 2 | API16 | Baloot action | `apps/api/b.ts` | khalidWorks | sol | high | #1 | N | READY_AFTER |\n'
            '| 3 | LR220C | Reveal scene | `apps/api/c.ts` | khalidWorks | sol | high | #1 | N | READY_AFTER |\n')
        self.base = next(row for row in read_backlog(self.config) if row['id'] == 'API09B')
        self.pr.update(number=1553, title='V14-API-09B-CORE dormant prepareV14ProjectLay',
            created_at='2026-11-01T12:36:45Z', merged_at='2026-11-01T13:19:00Z',
            merge_commit_sha='65acd81ae20b349c69f53039bc7b4af64525d7d8',
            html_url='https://github.com/Khalid9814/baloot-platform/pull/1553')
        self.partial_correction()
        self.inventory['active']['khalidWorks'] = ['impl-core']
        for _ in range(2):
            (self.directory / 'backlog.json').unlink(missing_ok=True)
            self.assertEqual(self.run_cycle(roadmap_fn=lambda *a, **k: ''), 0)
            rows = json.loads((self.directory / 'backlog.json').read_text())
            lookup = {row['id']: row for row in rows}
            row = lookup['API09B']
            self.assertEqual(row['status'], 'HELD')
            self.assertIn('Q-LAY', row['deps'][0])
            self.assertEqual(row['merged_pr_evidence'], [{'number': 1553, 'url': self.pr['html_url'],
                'sha': self.pr['merge_commit_sha'], 'merged_at': self.pr['merged_at']}])
            self.assertIn('MERGED (partial)', row['admission'])
            for ident in ('API16', 'LR220C'):
                dep = lookup[ident]
                self.assertIn('unresolved:API09B partial completion', dep['deps'])
                self.assertIn('dependency not MERGED', admission(dep, {1553}, [self.pr], {}, {}, self.config, lookup))
                # The admission API must also reject an unreconciled row dependency.
                raw = dict(dep, deps=['API09B'])
                self.assertIn('dependency not MERGED', admission(raw, {1553}, [self.pr], {}, {}, self.config, lookup))
            before = copy.deepcopy(rows)
            core, tables = render_roadmap(rows, self.snapshot, {}, [], self.config, NOW)
            self.assertIn('HELD=1', core)
            self.assertIn('unresolved:API09B partial completion', tables[0][1])
            self.assertEqual(rows, before)
        self.assertFalse((self.tasks / 'feeder.queue').exists())

    def test_partial_overlay_status_wins_over_task_liveness_and_pr_state(self):
        for status in ('HELD', 'WIP', 'READY_AFTER'):
            for active in ([], ['impl-core']):
                with self.subTest(status=status, active=active):
                    self.partial_correction(status)
                    self.inventory['active']['khalidWorks'] = active
                    for state, merged in (('open', None), ('closed', None), ('closed', '2026-11-01T11:10:00Z')):
                        self.pr.update(title='T-2 core', created_at='2026-11-01T10:45:00Z',
                                       state=state, merged_at=merged)
                        rows = read_backlog(self.config, snapshot=self.snapshot, inventory=self.inventory)
                        self.assertEqual(rows[0]['status'], status)
                        self.assertEqual(len(rows[0]['merged_pr_evidence']), int(merged is not None))
                        self.assertEqual(read_backlog(self.config, inventory=self.inventory)[0]['status'], status)

    def test_partial_live_reconciliation_cannot_promote_a_merged_slice(self):
        from backlog import reconcile_backlog
        row = copy.deepcopy(self.base)
        row.update(status='HELD', completion='partial', remaining_scope='Durable server wiring',
                   raw_disposition='WIP #21', verification={'fields': {'status': 'HELD'}})
        before = copy.deepcopy(row)
        derived = reconcile_backlog([row], self.snapshot)[0]
        self.assertEqual(derived['status'], 'HELD')
        self.assertEqual(derived['merged_pr_evidence'][0]['sha'], self.pr['merge_commit_sha'])
        self.assertEqual(row, before)

    def test_unflagged_active_task_merge_still_completes_control_row(self):
        entry = self.correction(status='WIP')
        entry['active_tasks'] = [{'machine': 'khalidWorks', 'task': 'impl-core',
                                  'started_at': '2026-11-01T10:30:00Z'}]
        self.write_overlay()
        self.pr.update(title='T-2 core', created_at='2026-11-01T10:45:00Z')
        row = read_backlog(self.config, snapshot=self.snapshot, inventory=self.inventory)[0]
        self.assertEqual(row['status'], 'ALREADY-DONE')
        self.assertIn('Live GitHub MERGED:', row['admission'])

    def test_partial_named_prs_record_merged_subset_and_enforce_sha_pins(self):
        entry = self.partial_correction()
        opened = dict(self.pr, number=22, state='open', merged_at=None,
                      html_url=URL[:-2] + '22')
        entry['named_prs'] = [{'number': 21, 'merge_sha': 'a' * 40}, {'number': 22}]
        entry['evidence'].append({'url': opened['html_url']})
        self.overlay['completion_reviews']['T-2']['evidence_urls'].append(opened['html_url'])
        self.write_overlay()
        self.snapshot['all_prs'].append(opened)
        row = read_backlog(self.config, snapshot=self.snapshot, inventory=self.inventory)[0]
        self.assertEqual(row['status'], 'HELD')
        self.assertEqual([pr['number'] for pr in row['merged_pr_evidence']], [21])
        for mutation in ('changed-sha', 'unmerged', 'missing'):
            snapshot = copy.deepcopy(self.snapshot)
            if mutation == 'changed-sha':
                snapshot['all_prs'][0]['merge_commit_sha'] = 'c' * 40
            elif mutation == 'unmerged':
                snapshot['all_prs'][0]['merged_at'] = None
            else:
                snapshot['all_prs'].pop(0)
            with self.subTest(mutation=mutation), self.assertRaises(ClosedError):
                read_backlog(self.config, snapshot=snapshot, inventory=self.inventory)

    def test_partial_dependency_remains_visible_in_pr_waiting_renderer(self):
        from backlog import reconcile_backlog
        from roadmap_view import waiting_on
        partial = dict(self.base, status='HELD', completion='partial', remaining_scope='Runtime',
                       raw_disposition='WIP #21', verification={'fields': {'status': 'HELD'}})
        dependent = dict(self.base, id='T-3', deps=['T-2'])
        rows = reconcile_backlog([partial, dependent], self.snapshot)
        self.assertEqual(reconcile_backlog(rows, self.snapshot), rows)
        pr = dict(self.pr, number=22, title='T-3 runtime', head={'ref': 't3'},
                  base={'ref': 'main'}, draft=False, mergeable=True)
        status = {'state': 'MERGE_ELIGIBLE', 'claude_pass': True, 'bot': {'state': 'clean'},
                  'open_threads': [], 'checks': {'missing': []}, 'signed_receipt': True}
        self.assertIn('T-2 partial completion', waiting_on(pr, status, rows, self.snapshot))

    def test_partial_fields_and_review_manifest_are_validated_fail_closed(self):
        mutations = (
            lambda e: e['fields'].update(completion='complete'),
            lambda e: e['fields'].update(completion=None),
            lambda e: e['fields'].update(remaining_scope='  '),
            lambda e: e['fields'].update(remaining_scope=42),
            lambda e: e['fields'].pop('completion'),
            lambda e: e.update(completion_resolution_url=URL),
            lambda e: e['fields'].pop('remaining_scope'),
            lambda e: e['fields'].pop('status'),
            lambda e: e['fields'].update(status='ALREADY-DONE'),
            lambda e: e['fields'].update(status='READY'),
            lambda e: e['fields'].update(status='OWNER-RESERVED'),
            lambda e: e.update(evidence=[]),
            lambda e: e.update(evidence=[{'url': 'https://example.com/not-evidence'}]),
            lambda e: self.overlay.pop('completion_reviews'),
            lambda e: self.overlay['completion_reviews'].clear(),
            lambda e: self.overlay['completion_reviews'].update(REMOVED=self.overlay['completion_reviews'].pop('T-2')),
            lambda e: self.overlay['completion_reviews']['T-2'].update(verified_at='2099-01-01T00:00:00Z'),
            lambda e: self.overlay['completion_reviews']['T-2'].update(verified_at=[]),
            lambda e: self.overlay['completion_reviews'].update({'T-2': []}),
            lambda e: self.overlay['completion_reviews']['T-2'].update(verified_at='bad'),
            lambda e: self.overlay['completion_reviews']['T-2'].update(extra=True),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=[]),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=URL),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=[URL, URL]),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=[URL + '0']),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=['https://example.com/bad']),
            lambda e: self.overlay['completion_reviews']['T-2'].update(evidence_urls=[URL]),
            lambda e: self.overlay['source'].update(expected_completion_reviews=0),
        )
        for index, mutate in enumerate(mutations):
            with self.subTest(index=index):
                entry = self.partial_correction()
                mutate(entry)
                self.write_overlay()
                with self.assertRaises(ClosedError):
                    read_backlog(self.config, snapshot=self.snapshot, inventory=self.inventory)

    def test_completion_metadata_cannot_be_orphaned_without_a_review(self):
        for fields, resolution in (({'completion': 'complete'}, None),
                                   ({'remaining_scope': 'unfinished'}, None),
                                   ({}, URL)):
            entry = self.correction(status='HELD', **fields)
            if resolution:
                entry['completion_resolution_url'] = resolution
            self.write_overlay()
            with self.subTest(fields=fields, resolution=resolution), self.assertRaises(ClosedError):
                read_backlog(self.config)

    def test_partial_flag_removal_requires_newer_distinct_evidence(self):
        resolution = 'https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-6559999999'
        for mutation in ('missing', 'old-url', 'same-time', 'unlisted', 'lost-history', 'null-review', 'valid'):
            with self.subTest(mutation=mutation):
                entry = self.partial_correction()
                del entry['fields']['completion']
                del entry['fields']['remaining_scope']
                entry['completion_resolution_url'] = resolution
                entry['verified_at'] = '2026-11-01T11:01:00Z'
                entry['evidence'].append({'url': resolution})
                if mutation == 'missing':
                    del entry['completion_resolution_url']
                elif mutation == 'old-url':
                    entry['completion_resolution_url'] = URL
                elif mutation == 'same-time':
                    entry['verified_at'] = NOW
                elif mutation == 'unlisted':
                    entry['evidence'].pop()
                elif mutation == 'lost-history':
                    entry['evidence'] = [{'url': resolution}]
                elif mutation == 'null-review':
                    self.overlay['completion_reviews']['T-2'] = None
                    del entry['completion_resolution_url']
                self.write_overlay()
                if mutation == 'valid':
                    self.pr.update(title='T-2 implementation', created_at='2026-11-01T10:45:00Z')
                    row = read_backlog(self.config, snapshot=self.snapshot, inventory=self.inventory)[0]
                    self.assertEqual(row['status'], 'ALREADY-DONE')
                else:
                    with self.assertRaises(ClosedError):
                        read_backlog(self.config)

    def test_partial_changed_or_removed_source_preserves_last_good_cache(self):
        original = self.plan.read_text()
        for mutation in ('changed', 'removed-source', 'removed-overlay'):
            with self.subTest(mutation=mutation):
                atomic_text(self.plan, original)
                self.partial_correction()
                atomic_json(self.directory / 'backlog.json', [{'last': 'good'}])
                if mutation == 'changed':
                    atomic_text(self.plan, original.replace('| Item |', '| Changed scope |'))
                elif mutation == 'removed-source':
                    atomic_text(self.plan, '\n'.join(original.splitlines()[:2]) + '\n')
                else:
                    self.overlay['rows'].clear()
                    self.write_overlay()
                self.assertEqual(self.run_cycle(), 2)
                self.assertEqual(json.loads((self.directory / 'backlog.json').read_text()), [{'last': 'good'}])


if __name__ == '__main__':
    unittest.main()
