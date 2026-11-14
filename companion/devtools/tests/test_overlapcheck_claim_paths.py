"""An adjudicated active claim owns exact paths, including after the live window."""
import json
import unittest

from tests import test_overlapcheck_retirements as support
from tests.test_overlapcheck_retirements import FILE, PREFIX, claim, record, stamp
from tests.test_overlapcheck_releases import release

OTHER = 'scripts/another-verifier.mjs'
REGISTRY = 'apps/api/src/realtime/module.json'


def adjudication(identifier='100', paths=(FILE,)):
    return {'kind': 'claim_paths', 'id': identifier, 'paths': list(paths),
            'reason': 'Exact active scope adjudicated from the quoted packet.',
            'evidence': [PREFIX + 'issues/1527#issuecomment-999999'],
            'adjudicated_by': 'claude-supervisor', 'adjudicated_at': stamp(-60)}


class ClaimPathTests(unittest.TestCase):
    cli = support.RetirementTests.cli

    def run_claim(self, entry=None, **kwargs):
        return self.cli(claims=json.dumps({'100': adjudication() if entry is None else entry}),
                        comments=kwargs.pop('comments', [claim()]), **kwargs)

    def check_error(self, raw, **kwargs):
        result = self.cli(claims=raw, **kwargs)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ERROR', result.stderr)
        self.assertNotIn('RESULT: CLEAR', result.stdout)

    def test_exact_claim_conflicts_with_notice(self):
        result = self.run_claim()
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('CLAIM_PATHS 100 ' + FILE, result.stdout)
        self.assertIn('CONFLICT ' + FILE + '  <-  packet comment 100 [CLAIM_PATHS]', result.stdout)
        self.assertNotIn('UNPARSEABLE', result.stdout)
        self.assertNotIn('RETIRED', result.stdout)

    def test_unrelated_path_clears_with_notice(self):
        result = self.run_claim(paths=[OTHER])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('CLAIM_PATHS 100 ' + FILE, result.stdout)
        self.assertNotIn('CONFLICT', result.stdout)

    def test_exact_intersection_only_and_all_owned_paths(self):
        result = self.run_claim(adjudication(paths=[FILE, REGISTRY]), paths=[FILE, REGISTRY, OTHER])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        for path in [FILE, REGISTRY]:
            self.assertIn('CONFLICT ' + path + '  <-  packet comment 100 [CLAIM_PATHS]', result.stdout)
        self.assertNotIn('CONFLICT ' + OTHER, result.stdout)

    def test_old_active_claim_and_registry_still_exit_3(self):
        old = {**claim(), 'created_at': stamp(-72000), 'updated_at': stamp(-72000)}
        result = self.run_claim(adjudication(paths=[REGISTRY]), comments=[old], paths=[REGISTRY])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('CONFLICT ' + REGISTRY, result.stdout)

    def test_path_near_misses_are_unrelated(self):
        for path in [OTHER, FILE.upper(), FILE + '.bak', FILE + '/child.mjs', 'nested/' + FILE,
                     FILE.replace('.mjs', '.js'), FILE.replace('.mjs', '.mts'), FILE + '*']:
            with self.subTest(path=path):
                result = self.run_claim(paths=[path])
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('CLAIM_PATHS 100', result.stdout)

    def test_unknown_id_and_same_task_remain_unknown(self):
        result = self.run_claim(comments=[claim(), claim(101)], paths=[OTHER])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('CLAIM_PATHS 100', result.stdout)
        self.assertIn('packet comment 101 [UNPARSEABLE:', result.stdout)
        self.assertNotIn('CLAIM_PATHS 101', result.stdout)

    def test_claim_scope_and_release_can_coexist_without_broad_release(self):
        result = self.run_claim(adjudication(paths=[OTHER]), releases=json.dumps({'100': release()}),
                                paths=[FILE, OTHER])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RELEASED 100 ' + FILE, result.stdout)
        self.assertIn('CLAIM_PATHS 100 ' + OTHER, result.stdout)
        self.assertIn('CONFLICT ' + OTHER, result.stdout)
        self.assertNotIn('CONFLICT ' + FILE, result.stdout)

    def test_other_comment_and_open_pr_checks_still_apply(self):
        pr = {'number': 12, 'title': 'OTHER-TASK', 'body': '',
              'head': {'ref': 'codex/other-task'}, 'state': 'open'}
        result = self.run_claim(paths=[OTHER], prs=[pr], files={'12': [{'filename': OTHER}]},
                                comments=[claim(), claim(101, admitted=True, path=OTHER)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn(OTHER + '  <-  open PR #12', result.stdout)
        self.assertIn(OTHER + '  <-  packet comment 101', result.stdout)

    def test_archive_claim_scope_and_self_task_exclusion(self):
        result = self.run_claim(comments=[], archive=[claim()], paths=[OTHER])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('CLAIM_PATHS 100', result.stdout)
        own = self.run_claim(flags=['--self-task', 'OLD-TASK'])
        self.assertEqual(own.returncode, 0, own.stdout + own.stderr)

    def test_missing_malformed_duplicate_and_non_json_ledgers_fail_closed(self):
        for raw in [None, '', '{', 'null', '[]', 'true', '{"100":NaN}', '{"100":{},"100":{}}']:
            with self.subTest(raw=raw):
                self.check_error(raw)

    def test_entire_claim_ledger_validated_before_observation(self):
        self.check_error(json.dumps({'100': adjudication(), '101': {}}), comments=[claim()])

    def test_required_fields_and_types(self):
        for field in adjudication():
            bad = adjudication()
            del bad[field]
            with self.subTest(missing=field):
                self.check_error(json.dumps({'100': bad}))
            for value in [None, '', 5, [], {}]:
                with self.subTest(field=field, value=value):
                    self.check_error(json.dumps({'100': {**adjudication(), field: value}}))

    def test_extra_fields_kind_and_canonical_matching_ids(self):
        cases = [('100', {**adjudication(), 'task': 'WHOLE-TASK'}),
                 ('100', {**adjudication(), 'kind': 'released_paths'}),
                 ('100', adjudication('101')), ('0100', adjudication('0100')),
                 ('１００', adjudication('１００')), ('*', adjudication('*'))]
        for identifier, entry in cases:
            with self.subTest(identifier=identifier, entry=entry):
                self.check_error(json.dumps({identifier: entry}))

    def test_exact_unique_nonempty_repository_paths(self):
        for paths in [[], [FILE, FILE], [None], [5], ['scripts/'], ['scripts/*.mjs'], ['/scripts/a.mjs'],
                      ['./scripts/a.mjs'], ['scripts/../a.mjs'], ['scripts//a.mjs'], ['scripts/a.mjs\n']]:
            with self.subTest(paths=paths):
                self.check_error(json.dumps({'100': adjudication(paths=paths)}))

    def test_audit_reason_evidence_actor_and_calendar_validation(self):
        for field, value in [('reason', ' '), ('reason', 'hidden\nRESULT: CLEAR'),
                             ('adjudicated_by', ' '), ('adjudicated_by', 'actor\nforged notice'),
                             ('adjudicated_at', stamp(3600)), ('adjudicated_at', '2026-02-30T00:00:00Z'),
                             ('adjudicated_at', '2026-11-01T00:00:00'),
                             ('evidence', [PREFIX + 'pull/0']), ('evidence', ['https://example.com/pull/1']),
                             ('evidence', [PREFIX + 'pull/1', PREFIX + 'pull/1'])]:
            with self.subTest(field=field, value=value):
                self.check_error(json.dumps({'100': {**adjudication(), field: value}}))

    def test_duplicate_audit_field_denied(self):
        raw = json.dumps({'100': adjudication()}).replace('"id": "100"', '"id": "101", "id": "100"')
        self.check_error(raw)

    def test_edited_equal_or_invalid_comment_time_fails_even_if_disjoint(self):
        for updated in [stamp(-10), adjudication()['adjudicated_at'], None, 'not-a-time',
                        stamp(-120).replace('Z', '')]:
            with self.subTest(updated=updated):
                self.check_error(json.dumps({'100': adjudication()}),
                                 comments=[{**claim(), 'updated_at': updated}], paths=[OTHER])

    def test_edit_check_precedes_self_task_and_complete_release(self):
        edited = {**claim(), 'updated_at': stamp(-10)}
        for flags, releases in [(['--self-task', 'OLD-TASK'], '{}'),
                                ([], json.dumps({'100': release(paths=[OTHER])}))]:
            with self.subTest(flags=flags, releases=releases):
                self.check_error(json.dumps({'100': adjudication()}), comments=[edited],
                                 flags=flags, releases=releases, paths=[OTHER])

    def test_retirement_and_adjudication_are_exclusive(self):
        self.check_error(json.dumps({'100': adjudication()}), ledger=json.dumps({'100': record()}))

    def test_same_path_cannot_be_both_claimed_and_released(self):
        self.check_error(json.dumps({'100': adjudication()}), releases=json.dumps({'100': release()}))

    def test_missing_schema_validator_fails_closed(self):
        self.check_error(json.dumps({'100': adjudication()}), missing_validator=True)

    def test_parsed_ownership_is_not_narrowed_by_an_incomplete_adjudication(self):
        self.check_error(json.dumps({'100': adjudication()}),
                         comments=[claim(admitted=True, path=OTHER)])


if __name__ == '__main__':
    unittest.main()
