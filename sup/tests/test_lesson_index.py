"""L1 bootstrap/health behavior; discovered by enforcement-selftest.sh."""
from contextlib import ExitStack
import copy
import fcntl
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import lesson_index as li
import lesson_select as ls
import health_invariants as health
import code_generation as code

TEXT = ('\nStanding lessons — قواعد\n\n'
        '55. Preserve every operative obligation and all its necessary exceptions.\n'
        '    Continuation with Arabic: قواعد محفوظة.\n'
        '    999. This indented numbered instruction belongs to lesson fifty-five.\n\n'
        '57. Keep stable historical IDs even when a legitimate number is absent.\n')


class Index(unittest.TestCase):
    def setUp(self):
        self.index = li.bootstrap(TEXT)

    def validate(self, index=None, text=TEXT):
        li.validate_generation(text, self.index if index is None else index,
                               li.empty_core(), li.empty_routing())

    def test_exact_round_trip_unicode_preamble_continuations_gap_and_eof(self):
        for text in (TEXT, TEXT.rstrip('\n'), TEXT.replace('\n', '\r\n')):
            index = li.bootstrap(text)
            self.assertEqual([r['id'] for r in index['lessons']], [55, 57])
            self.assertEqual(li.render_archive(index).encode(), text.encode())
            self.assertIn('    999.', index['lessons'][0]['source_text'])
            self.assertEqual(index, li.bootstrap(li.render_archive(index)))
            self.assertEqual(index['source_sha256'], li.sha256(text))

    def test_every_bootstrapped_record_retains_full_source_and_universal_applicability(self):
        for row in self.index['lessons']:
            self.assertEqual(row['state'], 'behaviour')
            self.assertEqual(row['review_status'], 'unreviewed')
            self.assertEqual(row['delivery'], 'full-text')
            self.assertEqual(row['tags'], [])
            self.assertEqual(row['applicability'], dict(roles=li.ROLES, flows=['*']))
            self.assertEqual(row['source_sha256'], li.sha256(row['source_text']))
        self.validate()

    def test_bad_archive_duplicate_out_of_order_empty_short_and_numeric_refused(self):
        for text in ('', 'Header only\n', '1. short\n', '1. '+'1'*50+'\n',
                     TEXT+'57. This duplicate top-level ID must never be admitted as a continuation.\n',
                     TEXT+'54. This descending top-level ID must never be renumbered automatically.\n'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                li.bootstrap(text)

    def test_stable_ids_missing_extra_renumbered_duplicate_and_reordered_refused(self):
        for mode in ('missing', 'extra', 'renumber', 'duplicate', 'reorder'):
            index = copy.deepcopy(self.index)
            if mode == 'missing': index['lessons'].pop()
            if mode == 'extra': index['lessons'].append(copy.deepcopy(index['lessons'][0]))
            if mode == 'renumber': index['lessons'][1]['id'] = 56
            if mode == 'duplicate': index['lessons'][1]['id'] = 55
            if mode == 'reorder': index['lessons'].reverse()
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, 'IDs'):
                self.validate(index)

    def test_source_changes_append_and_tampered_metadata_are_detected(self):
        for change in ('archive', 'append', 'hash', 'text', 'preamble', 'entry-hash'):
            index = copy.deepcopy(self.index); text = TEXT
            if change == 'archive': text = TEXT.replace('necessary', 'binding')
            if change == 'append': text += '58. A new supported append needs metadata reconciliation in stage two.\n'
            if change == 'hash': index['source_sha256'] = '0'*64
            if change == 'text': index['lessons'][0]['source_text'] += 'lost fidelity\n'
            if change == 'preamble': index['preamble'] = ''
            if change == 'entry-hash': index['lessons'][0]['source_sha256'] = '0'*64
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.validate(index, text)

    def test_stage_one_schema_cannot_authorize_omissions_or_unreviewed_rewrites(self):
        changes = dict(state='enforced-in-code', review_status='reviewed', delivery='operative',
                       tags=['security'], operative=['short rewrite'], coverage=['all'],
                       enforcement={'command': 'run-something'}, replacement={'ids': [57]},
                       applicability=dict(roles=['reviewer'], flows=['prep-review']),
                       id=True, extra='unknown')
        for field, value in changes.items():
            index = copy.deepcopy(self.index); index['lessons'][0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(index)
        for key, value in (('schema_version', 2), ('schema_version', True), ('unknown', 1)):
            index = copy.deepcopy(self.index); index[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.validate(index)

    def test_dependency_references_and_cycles_have_valid_and_invalid_pairs(self):
        self.index['lessons'][1]['dependencies'] = [55]
        self.validate()
        for dependencies in ([56], [57], [55, 55], [True]):
            index = copy.deepcopy(self.index)
            index['lessons'][0]['dependencies'] = dependencies
            with self.subTest(dependencies=dependencies), self.assertRaises(ValueError):
                self.validate(index)

    def test_empty_core_routes_and_closed_vocabulary_only(self):
        for schema in (li.INDEX_SCHEMA, li.CORE_SCHEMA, li.ROUTING_SCHEMA):
            li.Draft202012Validator.check_schema(schema)
        li.validate_generation(TEXT, self.index, li.empty_core(), li.empty_routing())
        core = li.empty_core(); core['rules'] = [{'text': 'Unreviewed core choice'}]
        with self.assertRaises(ValueError):
            li.validate_generation(TEXT, self.index, core, li.empty_routing())
        for key, value in (('routes', [{'tag': 'security'}]), ('tags', ['host-name']),
                           ('roles', ['other']), ('flows', ['other']), ('vocabulary_version', 2)):
            routing = li.empty_routing(); routing[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                li.validate_generation(TEXT, self.index, li.empty_core(), routing)


class FilesAndHealth(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name); self.rules = self.root/'rules'; self.rules.mkdir()
        self.source = self.rules/'standing-lessons.md'; self.source.write_bytes(TEXT.encode())
        self.lock = self.rules/'standing-lessons.md.lock'; self.lock.touch()
        self.publish(li.bootstrap(TEXT))

    def publish(self, index):
        for name, value in zip(li.FILES, (index, li.empty_core(), li.empty_routing())):
            (self.rules/name).write_text(json.dumps(value, ensure_ascii=False)+'\n')

    def test_generated_rules_load_and_select_from_exact_immutable_bytes(self):
        contents={'baloot-autopilot3/rules/standing-lessons.md':TEXT.encode()}
        expected={}
        for name, value in zip(li.FILES, (li.bootstrap(TEXT), li.empty_core(), li.empty_routing())):
            raw=(json.dumps(value, ensure_ascii=False)+'\n').encode()
            contents['baloot-autopilot3/rules/'+name]=raw
            expected[name]=raw
        root=self.root/'generated'
        generation=code.materialize(root,contents,'d'*40)
        rules=generation/'baloot-autopilot3/rules'
        self.assertEqual(li.load_generation(rules)['text'],TEXT)
        self.assertEqual({name:(rules/name).read_bytes() for name in li.FILES},expected)
        selected=ls.select(rules,'prep','*')
        self.assertEqual(selected['manifest']['selected_ids'],[55,57])
        self.assertEqual(selected['text'],TEXT)

    def test_real_validator_cli_valid_invalid_pair_is_read_only(self):
        before = {p.name: p.read_bytes() for p in self.rules.iterdir()}
        result = subprocess.run([sys.executable, '-B', str(SUP/'lesson_index.py'), str(self.rules)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('2 lessons', result.stdout)
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.rules.iterdir()})
        self.source.write_text(TEXT+'58. A new lesson appended while legacy publication is still active.\n')
        result = subprocess.run([sys.executable, '-B', str(SUP/'lesson_index.py'), str(self.rules)],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 1)
        self.assertIn('IDs', result.stderr)
        self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')

    def test_json_duplicate_keys_malformed_and_missing_files_warn_then_recover(self):
        target = self.rules/li.FILES[0]
        for raw in ('{"schema_version":1,"schema_version":1}', '{broken', '[]', '\ufffd'):
            target.write_text(raw)
            self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')
        for name in li.FILES:
            self.publish(li.bootstrap(TEXT)); (self.rules/name).unlink()
            self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')
        self.publish(li.bootstrap(TEXT)); self.assertEqual(health.lesson_index_alerts(self.rules), {})

    def test_writer_lock_is_nonblocking_and_pending_journal_is_not_healthy(self):
        with self.lock.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError): li.validate_files(self.rules)
            self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')
        pending = self.rules/'.standing-lessons.pending'; pending.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'pending'): li.validate_files(self.rules)
        pending.unlink(); self.assertEqual(li.validate_files(self.rules), 2)
        self.lock.unlink()
        self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')
        self.assertFalse(self.lock.exists(), 'shadow reader must not create a writer lock')

    def test_live_lessons_reader_preserves_legacy_crit_and_shadow_warn(self):
        self.assertEqual(health.lessons_alerts(self.source), {})
        self.source.write_text(TEXT+'58. short\n')
        alerts = health.lessons_alerts(self.source)
        self.assertEqual(alerts['lessons-text'][0], 'CRIT')
        self.assertEqual(alerts['lessons-index-shadow'][0], 'WARN')

    def test_shadow_dependency_and_deadline_failures_never_escalate(self):
        for error in (ImportError('validator unavailable'), health.ObservationDeadline('fixture')):
            with patch.object(ls, 'load_generation', side_effect=error):
                self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')

    def test_actual_health_check_publishes_stale_index_warn_repeatedly_and_recovers(self):
        state = self.root/'state'; state.mkdir()
        self.source.write_text(TEXT+'58. A new legacy append must only warn during metadata migration.\n')
        with ExitStack() as stack:
            stack.enter_context(patch.object(health, 'A', str(self.root)))
            stack.enter_context(patch.object(health, 'S', str(state)))
            stack.enter_context(patch('agreement_producer.wait_alerts', return_value={}))
            stack.enter_context(patch.object(health.subprocess, 'run', return_value=
                                           subprocess.CompletedProcess([], 0, '', '')))
            for name in ('deps_alerts', 'ledger_alerts', 'plan_alerts', 'results_alerts', 'nochange_alerts', 'selftest_alerts', 'blocker_alerts'):
                stack.enter_context(patch.object(health, name, return_value={}))
            snapshots = []
            for _ in range(4):
                alerts = health.check(publish=snapshots.append)
                self.assertEqual(alerts, {'lessons-index-shadow': alerts['lessons-index-shadow']})
                self.assertEqual(alerts['lessons-index-shadow'][0], 'WARN')
            self.assertIn('lessons-index-shadow', snapshots[-1])
            self.publish(li.bootstrap(self.source.read_text()))
            self.assertEqual(health.check(), {})


if __name__ == '__main__':
    unittest.main()
