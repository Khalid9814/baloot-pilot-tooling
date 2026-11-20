"""Stage 3 step 1: validated shadow selection, no consumer switching."""
import copy
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import health_invariants as health
import lesson_index as li
import lesson_select as ls

TEXT = ('\nStanding lessons — قواعد\n\n'
        '55. Preserve the complete rule with every necessary condition and exception.\n'
        '    Keep this continuation: قواعد محفوظة.\n\n'
        '57. Preserve stable historical IDs and never hide unreviewed instructions.\n')


class Selection(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.rules = Path(self.tmp.name)
        self.source = self.rules/'standing-lessons.md'
        self.source.write_bytes(TEXT.encode())
        self.lock = self.rules/'standing-lessons.md.lock'
        self.lock.touch()
        self.publish(li.bootstrap(TEXT))

    def publish(self, index, core=None, routing=None):
        for name, value in zip(li.FILES, (index, core or li.empty_core(),
                                         routing or li.empty_routing())):
            (self.rules/name).write_text(json.dumps(value, ensure_ascii=False)+'\n')

    def cli(self, command, *args):
        return subprocess.run([sys.executable, '-B', str(SUP/'lesson_select.py'),
                               command, str(self.rules), *args], capture_output=True,
                              text=True, timeout=20)

    def test_each_role_flow_includes_every_unclassified_lesson_and_exact_source(self):
        for role, applicability in ls.ROLE_MAP.items():
            for flow in [*li.FLOWS, 'supervisor-maintenance', '*', 'future-flow']:
                with self.subTest(role=role, flow=flow):
                    result = ls.select(self.rules, role, flow)
                    self.assertEqual(result['text'], TEXT)
                    manifest = result['manifest']
                    self.assertEqual(manifest['selected_ids'], [55, 57])
                    self.assertEqual(manifest['omitted_ids'], [])
                    self.assertEqual(manifest['applicability_role'], applicability)
                    self.assertEqual(manifest['flow'], flow)
                    self.assertEqual(manifest['reasons'], {
                        '55': ['unreviewed: retain full source'],
                        '57': ['unreviewed: retain full source']})

    def test_unknown_role_and_flow_cannot_narrow_selection(self):
        result = ls.select(self.rules, 'unknown', 'unknown')
        self.assertEqual(result['text'], TEXT)
        self.assertIsNone(result['manifest']['applicability_role'])

    def test_valid_dependencies_do_not_duplicate_or_omit_lessons(self):
        index = li.bootstrap(TEXT)
        index['lessons'][1]['dependencies'] = [55]
        self.publish(index)
        self.assertEqual(ls.select(self.rules, 'cloud-review', 'prep-review')['text'], TEXT)
        self.assertEqual(ls.check_shadow(self.rules), 2)

    def test_manifest_is_deterministic_and_hashes_exact_generation_files(self):
        before = {p.name: p.read_bytes() for p in self.rules.iterdir()}
        first = ls.select(self.rules, 'prep', 'prep-fix')
        self.assertEqual(first, ls.select(self.rules, 'prep', 'prep-fix'))
        self.assertEqual(first['manifest']['hashes'], {
            name: hashlib.sha256(data).hexdigest() for name, data in before.items()
            if name != self.lock.name})
        self.assertEqual(before, {p.name: p.read_bytes() for p in self.rules.iterdir()})
        index = li.bootstrap(TEXT); index['lessons'][1]['dependencies'] = [55]
        self.publish(index)
        after = ls.select(self.rules, 'prep', 'prep-fix')
        self.assertEqual(after['text'], first['text'])
        self.assertNotEqual(after['manifest']['generation'], first['manifest']['generation'])

    def test_size_report_one_snapshot_all_roles_utf8_bytes_and_no_omitted_ids(self):
        with patch.object(ls, 'load_generation', wraps=ls.load_generation) as load:
            report = ls.size_report(self.rules, 'prep-fix')
        load.assert_called_once_with(self.rules)
        self.assertEqual(list(report['roles']), list(ls.ROLE_MAP))
        self.assertGreater(len(TEXT.encode()), len(TEXT))
        for row in report['roles'].values():
            self.assertEqual((row['delivered_count'], row['archive_count']), (2, 2))
            self.assertEqual((row['delivered_bytes'], row['archive_bytes']),
                             (len(TEXT.encode()), len(TEXT.encode())))
            self.assertEqual(row['selected_ids'], [55, 57])
            self.assertEqual(row['omitted_ids'], [])

    def test_cli_select_manifest_report_and_check_output(self):
        result = self.cli('select', '--role', 'baloot', '--flow', 'autopilot')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, TEXT)
        result = self.cli('select', '--role', 'cloud-review', '--manifest')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['selected_ids'], [55, 57])
        result = self.cli('report', '--flow', 'future-flow')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), ls.size_report(self.rules, 'future-flow'))
        result = self.cli('check')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('all four roles; no omissions', result.stdout)

    def test_corrupt_index_fails_closed_no_text_or_partial_report(self):
        for raw in ('{broken', '[]', '{"schema_version":1,"schema_version":1}'):
            (self.rules/li.FILES[0]).write_text(raw)
            for command, args in [('select', ['--role', 'prep']), ('report', []), ('check', [])]:
                with self.subTest(raw=raw, command=command):
                    result = self.cli(command, *args)
                    self.assertEqual(result.returncode, 1)
                    self.assertEqual(result.stdout, '')
                    self.assertIn('lesson selection invalid:', result.stderr)

    def test_stale_generation_and_tampered_source_fail_closed(self):
        for changed in (TEXT.replace('necessary', 'binding'),
                        TEXT+'58. Every newly appended lesson must be in the coherent generation.\n'):
            self.source.write_text(changed)
            result = self.cli('select', '--role', 'supervisor')
            self.assertEqual(result.returncode, 1)
            self.assertEqual(result.stdout, '')
            self.assertRegex(result.stderr, 'source hash mismatch|IDs')
            self.assertEqual(health.lesson_index_alerts(self.rules)['lessons-index-shadow'][0], 'WARN')

    def test_v1_cannot_authorize_core_routes_classification_or_narrowing(self):
        original = li.bootstrap(TEXT)
        for field, value in [('tags', ['security']), ('review_status', 'reviewed'),
                             ('applicability', dict(roles=['reviewer'], flows=['prep-review']))]:
            index = copy.deepcopy(original); index['lessons'][0][field] = value
            self.publish(index)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'metadata'):
                ls.select(self.rules, 'prep', 'prep-fix')
        core = li.empty_core(); core['rules'] = [{'id': 'core-1', 'source_ids': [55]}]
        routing = li.empty_routing(); routing['routes'] = [{'roles': ['reviewer'], 'tags': ['security']}]
        for c, r in [(core, li.empty_routing()), (li.empty_core(), routing)]:
            self.publish(original, c, r)
            with self.assertRaisesRegex(ValueError, 'metadata'):
                ls.size_report(self.rules)

    def test_missing_metadata_bad_encoding_and_schema_version_fail_closed(self):
        for name in li.FILES:
            self.publish(li.bootstrap(TEXT)); (self.rules/name).unlink()
            with self.subTest(missing=name), self.assertRaises(OSError):
                ls.select(self.rules, 'prep', '*')
        self.publish(li.bootstrap(TEXT)); (self.rules/li.FILES[0]).write_bytes(b'\xff')
        with self.assertRaises(UnicodeError): ls.check_shadow(self.rules)
        index = li.bootstrap(TEXT); index['schema_version'] = 2
        self.publish(index)
        with self.assertRaisesRegex(ValueError, 'metadata'): ls.size_report(self.rules)

    def test_busy_lock_pending_recovery_and_missing_lock_fail_closed(self):
        with self.lock.open('rb') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError): ls.size_report(self.rules)
        pending = self.rules/'.standing-lessons.pending'; pending.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'pending'): ls.check_shadow(self.rules)
        pending.unlink(); self.lock.unlink()
        with self.assertRaises(FileNotFoundError): ls.select(self.rules, 'prep', '*')
        self.assertFalse(self.lock.exists())

    def test_generation_metadata_is_read_while_shared_writer_lock_is_held(self):
        os_open = li.os.open
        checked = []
        def open_with_writer_attempt(path, flags, *args, **kwargs):
            name = Path(path).name
            if name in li.FILES:
                lock_fd = os_open(self.lock, os.O_RDONLY)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    checked.append(name)
                finally:
                    li.os.close(lock_fd)
            return os_open(path, flags, *args, **kwargs)
        with patch.object(li.os, 'open', open_with_writer_attempt):
            self.assertEqual(ls.check_shadow(self.rules), 2)
        self.assertEqual(checked, list(li.FILES))

    def test_shadow_runs_each_role_and_warns_on_missing_id_or_changed_content(self):
        selector = ls._select
        for fault in ('id', 'omitted', 'text'):
            calls = []
            def broken(generation, role, flow):
                calls.append(role)
                result = selector(generation, role, flow)
                if role == 'supervisor':
                    if fault == 'id': result['manifest']['selected_ids'].pop()
                    if fault == 'omitted': result['manifest']['omitted_ids'] = [57]
                    if fault == 'text': result['text'] = result['text'][:-1]
                return result
            with patch.object(ls, '_select', side_effect=broken):
                alerts = health.lesson_index_alerts(self.rules)
            self.assertEqual(calls, list(ls.ROLE_MAP))
            self.assertEqual(alerts['lessons-index-shadow'][0], 'WARN')
            self.assertIn('coverage mismatch for supervisor', alerts['lessons-index-shadow'][1])
        self.assertEqual(health.lesson_index_alerts(self.rules), {})


if __name__ == '__main__':
    unittest.main()
