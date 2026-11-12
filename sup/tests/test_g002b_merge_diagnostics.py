"""G002b: preserve refusal decisions and expose their exact condition."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from plan_completion import Completion
from plan_evidence import Provider
from plan_heavy import gate_rows
from plan_records import sha
import plan_pr
from sup.tests import test_enforce_0c as fixtures
from sup.tests import test_g002_merge_producer as producer_fixtures


class CompletionDiagnostics(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.Core(); self.fixture.setUp()
        self.p = self.fixture.p
        self.s = fixtures.slice_('S', kind='PR')
        self.pr, self.record = self.fixture.pr_fixture(self.s)
        self.engine = self.fixture.engine([self.s])

    def test_positive_and_silent_missing_scope_then_repair(self):
        self.assertTrue(self.engine.merge_ready(1))
        self.assertEqual(self.engine.problems, {})
        self.s['expected_files'] = []; self.p.packet_paths = lambda code: []
        self.assertFalse(self.engine.merge_ready(1))
        self.assertIn('expected_files', self.engine.problems['S'])
        self.assertIn('EXPECTED_FILES', self.engine.problems['S'])
        self.s['expected_files'] = ['a.txt']
        self.assertTrue(self.engine.merge_ready(1))

    def test_every_complete_refusal_has_a_condition(self):
        # Each independent fixture reaches the named check with earlier inputs valid.
        cases = [
            ('up_to_date', lambda: setattr(self.p, 'current', False)),
            ('identifies', lambda: self.pr.update(title='different', body='different')),
            ('expected_files', lambda: self.s.update(expected_files=['../escape'])),
            ('expected_files', lambda: setattr(self.p, 'paths', ['outside.txt'])),
            ('expected_files', lambda: setattr(self.p, 'paths', ['outside.txt', 7])),
            ('ci_green', lambda: setattr(self.p, 'green', False)),
            ('merge_record', lambda: self.pr.update(body='(S)')),
            ('verify_agreement', lambda: setattr(self.p, 'verify_agreement', lambda *a: False)),
            ('scope', lambda: self.record['author_assessment'].update(scope=['other.txt'])),
            ('independent', lambda: self.record['independent_review'].update(head='f'*40)),
            ('slice/objective', lambda: self.record.update(objective='other')),
            ('gate_pass', lambda: setattr(self.p, 'gate_rows', [])),
            ('merge_checks', lambda: self.s.update(depends_on=['MISSING'])),
            ('owner_merge', lambda: (setattr(self.p, 'paths', ['AGENTS.md']), self.s.update(expected_files=['AGENTS.md']))),
            ('github_approval', lambda: (setattr(self.p, 'paths', ['.github/a']), self.s.update(expected_files=['.github/a']), setattr(self.p.owner, 'exact_ok', False))),
        ]
        for condition, mutate in cases:
            with self.subTest(condition=condition):
                self.setUp(); mutate()
                if condition not in ('identifies', 'merge_record'):
                    self.fixture.publish(self.pr, self.record)
                # Publish strips optional assessment scope; it is retained in record.
                self.assertFalse(plan_pr.complete(self.pr, self.s, self.engine, require_merged=False))
                self.assertIn(condition, self.engine.problems['S'])

    def test_merge_check_diagnostic_names_missing_dependency(self):
        self.s['depends_on'] = ['MISSING']
        self.assertFalse(self.engine.merge_ready(1))
        self.assertIn('MISSING', self.engine.problems['S'])

    def test_identity_exception_is_recorded_and_still_raised(self):
        self.pr['title'] = 'unknown'; self.pr['body'] = ''
        with self.assertRaisesRegex(ValueError, 'task identity'):
            self.engine.merge_ready(1)
        self.assertIn('identity', self.engine.problems['PR #1'])

    def test_evidence_exception_keeps_exception_and_records_condition(self):
        self.p.ci_green = lambda head: (_ for _ in ()).throw(ValueError('checks unreadable'))
        with self.assertRaisesRegex(ValueError, 'checks unreadable'):
            self.engine.merge_ready(1)
        self.assertIn('checks unreadable', self.engine.problems['S'])

    def test_standalone_completion_contains_evidence_error_with_diagnostic(self):
        self.p.ci_green=lambda head:(_ for _ in ()).throw(ValueError('checks unreadable'))
        self.assertFalse(plan_pr.complete(self.pr,self.s,self.engine,require_merged=False))
        self.assertIn('checks unreadable',self.engine.problems['S'])


class ArchivePaths(unittest.TestCase):
    def test_relative_state_absolute_archive_and_reverse(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)/'state'; (state/'gate-logs').mkdir(parents=True)
            raw = b'actual gate output\n'; digest = sha(raw)
            log = state/'gate-logs'/(digest+'.log'); log.write_bytes(raw)
            from sup.tests.gate_manifest_fixture import write
            write(log,'a'*40,output=log.with_suffix('.manifest.json'))
            relative = Path(os.path.relpath(state, Path.cwd()))
            for state_path, archive_path in [(relative, log), (state, Path(os.path.relpath(log, Path.cwd()))), (relative, Path(os.path.relpath(log, Path.cwd()))), (state, log)]:
                with self.subTest(state=state_path, archive=archive_path):
                    p = Provider.__new__(Provider); p.state = state_path; p.inputs = {}
                    text = f'2026-11-12T00:00:00Z\t'+ 'a'*40 + f'\ttopic\t{digest}\theavy\t{archive_path}\n'
                    self.assertEqual(len(gate_rows(text, p.archive)), 1)

    def test_archive_outside_or_symlink_still_refuses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); state = root/'state'; (state/'gate-logs').mkdir(parents=True)
            p = Provider.__new__(Provider); p.state = state; p.inputs = {}
            outside = root/('a'*64+'.log'); outside.write_bytes(b'outside')
            for path in (outside, state/'gate-logs'/'invalid.log'):
                with self.assertRaises(ValueError): p.archive(path)
            link = state/'gate-logs'/outside.name; link.symlink_to(outside)
            with self.assertRaises(ValueError): p.archive(link)
            (state/'gate-logs').rename(state/'real-logs')
            (state/'gate-logs').symlink_to(state/'real-logs', target_is_directory=True)
            with self.assertRaises(ValueError): p.archive(state/'gate-logs'/outside.name)


class HistoricalRetention(unittest.TestCase):
    setUp = producer_fixtures.AuthorProducer.setUp
    comment = producer_fixtures.AuthorProducer.comment
    collect = producer_fixtures.AuthorProducer.collect
    api = producer_fixtures.AuthorProducer.api
    produce = producer_fixtures.AuthorProducer.produce

    def test_existing_assessment_backfills_only_verified_real_author(self):
        value = self.produce()
        path = self.state/'author-assessments'/f'7-{producer_fixtures.H}.json'
        path.unlink()
        self.assertEqual(self.produce(), value)
        self.assertTrue(path.exists(), 'historical exact-head evidence must repair missing retention')
        import json
        self.assertEqual(json.loads(path.read_text()), value['author_assessment'])
        path.unlink(); self.author['body'] += '\nedited pinned source'
        with self.assertRaisesRegex(ValueError, 'hash differs'): self.produce()
        self.assertFalse(path.exists(), 'invalid evidence must not be retained')

    def test_missing_or_newer_block_never_backfills(self):
        self.produce()
        path = self.state/'author-assessments'/f'7-{producer_fixtures.H}.json'; path.unlink()
        self.comment(9, self.author['body'].replace('(APPROVE)', '(BLOCK)').replace('VERDICT: APPROVE', 'VERDICT: BLOCK'))
        with self.assertRaises(ValueError): self.produce()
        self.assertFalse(path.exists())


if __name__ == '__main__': unittest.main()
