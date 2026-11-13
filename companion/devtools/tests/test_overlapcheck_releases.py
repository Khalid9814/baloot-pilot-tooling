"""Path releases never grant whole-comment or task-wide retirement."""
import json
import unittest

from tests import test_overlapcheck_retirements as support
from tests.test_overlapcheck_retirements import FILE, PREFIX, claim, record, stamp

OTHER = 'scripts/another-verifier.mjs'


def release(identifier='100', paths=(FILE,)):
    entry = record()
    del entry['task']
    return {**entry, 'kind': 'released_paths', 'id': identifier, 'paths': list(paths)}


class ReleasedPathTests(unittest.TestCase):
    cli = support.RetirementTests.cli

    def check_error(self, raw, **kwargs):
        result = self.cli(releases=raw, **kwargs)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ERROR', result.stderr)
        self.assertNotIn('RESULT: CLEAR', result.stdout)
        self.assertNotIn('RELEASED', result.stdout)

    def test_exact_released_path_skips_unknown_scope_with_notice(self):
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim()])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertNotIn('RETIRED', result.stdout)
        self.assertNotIn('UNPARSEABLE', result.stdout)

    def test_parsed_released_path_skipped(self):
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim(admitted=True)])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)

    def test_other_paths_same_id_still_conflict(self):
        body = claim(admitted=True)
        body['body'] += f', `{OTHER}`'
        result = self.cli(releases=json.dumps({'100': release()}), comments=[body], paths=[FILE, OTHER])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertIn(OTHER + '  <-  packet comment 100', result.stdout)
        self.assertNotIn(FILE + '  <-  packet comment 100', result.stdout)

    def test_unparseable_remainder_stays_closed(self):
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim()], paths=[FILE, OTHER])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertIn('packet comment 100 [UNPARSEABLE:', result.stdout)

    def test_unknown_id_still_exit_3(self):
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim(101)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('packet comment 101 [UNPARSEABLE:', result.stdout)
        self.assertNotIn('RELEASED', result.stdout)

    def test_unknown_path_and_near_misses_still_exit_3(self):
        paths = [OTHER, FILE.upper(), FILE + '.bak', FILE + '/child.mjs', 'nested/' + FILE,
                 FILE.replace('.mjs', '.js'), FILE.replace('.mjs', '.mts'), FILE + '*']
        for path in paths:
            with self.subTest(path=path):
                result = self.cli(releases=json.dumps({'100': release()}), comments=[claim()], paths=[path])
                self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
                self.assertIn('packet comment 100 [UNPARSEABLE:', result.stdout)
                self.assertNotIn('RELEASED', result.stdout)

    def test_other_comment_same_task_still_conflicts(self):
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim(), claim(101, admitted=True)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn(FILE + '  <-  packet comment 101', result.stdout)

    def test_open_pr_file_still_conflicts(self):
        pr = {'number': 12, 'title': 'OLD-TASK', 'body': 'TASK_CODE: OLD-TASK',
              'head': {'ref': 'codex/old-task'}, 'state': 'open'}
        result = self.cli(releases=json.dumps({'100': release()}), comments=[claim()], prs=[pr],
                          files={'12': [{'filename': FILE}]})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertIn(FILE + '  <-  open PR #12', result.stdout)

    def test_archive_release_and_notice_only_requested_paths(self):
        result = self.cli(releases=json.dumps({'100': release(paths=[OTHER, FILE])}), archive=[claim()])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertNotIn(OTHER, result.stdout)

    def test_missing_malformed_and_duplicate_release_ledgers_fail_closed(self):
        for raw in [None, '', '{', 'null', '[]', 'true', '{"100":NaN}', '{"100":{},"100":{}}']:
            with self.subTest(raw=raw):
                self.check_error(raw)

    def test_full_release_ledger_validated_before_any_skip(self):
        self.check_error(json.dumps({'100': release(), '101': {}}), comments=[claim()])

    def test_release_fields_are_required_and_typed(self):
        for field in release():
            bad = release()
            del bad[field]
            with self.subTest(missing=field):
                self.check_error(json.dumps({'100': bad}))
            for value in [None, '', 5, [], {}]:
                with self.subTest(field=field, value=value):
                    self.check_error(json.dumps({'100': {**release(), field: value}}))

    def test_release_schema_disallows_extra_fields_wrong_kind_and_ids(self):
        cases = [('100', {**release(), 'task': 'WHOLE-TASK'}),
                 ('100', {**release(), 'kind': 'retired'}), ('100', release('101')),
                 ('0100', release('0100')), ('１００', release('１００')), ('*', release('*'))]
        for identifier, entry in cases:
            with self.subTest(identifier=identifier, entry=entry):
                self.check_error(json.dumps({identifier: entry}))

    def test_release_paths_must_be_exact_unique_repository_files(self):
        for paths in [[], [FILE, FILE], [None], [5], ['scripts/'], ['scripts/*.mjs'], ['/scripts/a.mjs'],
                      ['./scripts/a.mjs'], ['scripts/../a.mjs'], ['scripts//a.mjs'], ['scripts/a.mjs\n']]:
            with self.subTest(paths=paths):
                self.check_error(json.dumps({'100': release(paths=paths)}))

    def test_release_audit_values_checked(self):
        for field, value in [('reason', ' '), ('reason', 'hidden\nRESULT: CLEAR'),
                             ('retired_at', stamp(3600)), ('retired_at', '2026-02-30T00:00:00Z'),
                             ('evidence', [PREFIX + 'pull/0']), ('evidence', ['https://example.com/pull/1'])]:
            with self.subTest(field=field, value=value):
                self.check_error(json.dumps({'100': {**release(), field: value}}))

    def test_duplicate_release_audit_field_denied(self):
        raw = json.dumps({'100': release()}).replace('"id": "100"', '"id": "101", "id": "100"')
        self.check_error(raw)

    def test_comment_changed_since_release_fails_closed(self):
        for updated_at in [stamp(-10), release()['retired_at'], None, 'not-a-time']:
            with self.subTest(updated_at=updated_at):
                self.check_error(json.dumps({'100': release()}), comments=[{**claim(), 'updated_at': updated_at}])

    def test_same_id_cannot_be_both_retired_and_path_released(self):
        self.check_error(json.dumps({'100': release()}), ledger=json.dumps({'100': record()}))


if __name__ == '__main__':
    unittest.main()
