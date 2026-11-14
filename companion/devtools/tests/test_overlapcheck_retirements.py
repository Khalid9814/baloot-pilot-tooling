"""Exercise the real CLI with an isolated ledger and deterministic GitHub data."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SOURCE = Path(os.environ.get('OVERLAPCHECK_SOURCE', Path(__file__).parents[1] / 'overlapcheck.py'))
DEVTOOLS = Path(__file__).parents[1]
HELPER = Path(os.environ.get('OVERLAPCHECK_RETIREMENTS_SOURCE', DEVTOOLS / 'overlap_retirements.py'))
CLAIMS_HELPER = Path(os.environ.get('OVERLAPCHECK_CLAIM_PATHS_SOURCE', DEVTOOLS / 'overlap_claim_paths.py'))
FILE = 'scripts/verify-mobile-reconnect-resync-privacy-runtime.mjs'
PREFIX = 'https://github.com/Khalid9814/baloot-platform/'
NOW = datetime.now(timezone.utc).replace(microsecond=0)


def stamp(delta):
    return (NOW + timedelta(seconds=delta)).isoformat().replace('+00:00', 'Z')


def record(task='OLD-TASK'):
    return {'task': task, 'reason': 'Superseded by the recorded continuation; no current path ownership.',
            'evidence': [PREFIX + 'issues/1527#issuecomment-999999'],
            'retired_by': 'Codex; Claude approval ' + PREFIX + 'issues/1527#issuecomment-999998',
            'retired_at': stamp(-60)}


def claim(identifier=100, task='OLD-TASK', admitted=False, path=FILE):
    declaration = f'EXPECTED_FILES: `{path}`' if admitted else 'EXPECTED_FILES: unsupported scope'
    return {'id': identifier, 'body': f'TASK_CODE: {task}\nSTATUS: READY-NOW\n{declaration}',
            'created_at': stamp(-120), 'updated_at': stamp(-120), 'user': {'login': 'owner'}}


FAKE_GH = '''import json, os, sys
from urllib.parse import parse_qs, urlsplit
data = json.load(open(os.environ['OVERLAP_FIXTURE']))
url = urlsplit(sys.argv[-1])
query = parse_qs(url.query)
if url.path.endswith('/pulls'):
    result = data['prs'] if query.get('state') == ['open'] else data['closed']
elif '/pulls/' in url.path:
    number = url.path.split('/pulls/')[1].split('/')[0]
    result = data['files'].get(number, [])
elif '/branches/' in url.path:
    result = None
elif '/issues/1527/comments' in url.path:
    result = data['comments']
elif '/issues/929/comments' in url.path:
    result = data['archive']
else:
    raise RuntimeError('unexpected endpoint: ' + sys.argv[-1])
print(json.dumps(result))
'''


class RetirementTests(unittest.TestCase):
    def cli(self, ledger='{}', comments=(), prs=(), files=None, closed=(), archive=(), flags=(),
            missing_validator=False, releases='{}', paths=(FILE,), claims='{}'):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            devtools = root / 'devtools'
            devtools.mkdir()
            shutil.copyfile(SOURCE, devtools / 'overlapcheck.py')
            helper = HELPER
            if helper.exists():
                (devtools / helper.name).symlink_to(helper)
            if CLAIMS_HELPER.exists():
                (devtools / CLAIMS_HELPER.name).symlink_to(CLAIMS_HELPER)
            if missing_validator:
                (devtools / 'jsonschema.py').write_text("raise ImportError('validator absent')\n")
            (root / 'conductor').symlink_to(DEVTOOLS.parent / 'conductor', target_is_directory=True)
            if ledger is not None:
                (devtools / 'overlap-retired-claims.json').write_text(ledger, encoding='utf-8')
            if releases is not None:
                (devtools / 'overlap-released-paths.json').write_text(releases, encoding='utf-8')
            if claims is not None:
                (devtools / 'overlap-claim-paths.json').write_text(claims, encoding='utf-8')
            fixture = root / 'github.json'
            fixture.write_text(json.dumps({'comments': list(comments), 'archive': list(archive),
                                          'prs': list(prs), 'files': files or {}, 'closed': list(closed)}))
            executable = root / 'gh'
            executable.write_text(f'#!{sys.executable}\n' + FAKE_GH)
            executable.chmod(0o755)
            env = {**os.environ, 'PATH': str(root) + os.pathsep + os.environ['PATH'],
                   'OVERLAP_FIXTURE': str(fixture), 'PYTHONDONTWRITEBYTECODE': '1'}
            return subprocess.run([sys.executable, str(devtools / 'overlapcheck.py'), *flags, *paths],
                                  cwd=root, env=env, capture_output=True, text=True, timeout=15)

    def test_exact_retired_id_skipped_with_notice(self):
        result = self.cli(json.dumps({'100': record()}), [claim()])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ' + record()['reason'], result.stdout)
        self.assertNotIn('UNPARSEABLE', result.stdout)
        self.assertIn('RESULT: CLEAR', result.stdout)

    def test_unknown_id_still_unparseable_exit_3(self):
        result = self.cli(json.dumps({'100': record()}), [claim(101)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('packet comment 101 [UNPARSEABLE:', result.stdout)
        self.assertNotIn('RETIRED', result.stdout)

    def test_empty_ledger_preserves_fail_closed(self):
        result = self.cli('{}', [claim()])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('UNPARSEABLE', result.stdout)

    def test_malformed_ledger_fails_closed_even_without_claims(self):
        bad = [None, '', '{', 'null', '[]', 'true', '{"100":NaN}', '{"100":Infinity}',
               '{"100":{},"100":{}}', json.dumps({'100': record(), 'bad-id': record()})]
        for raw in bad:
            with self.subTest(ledger=raw):
                result = self.cli(raw)
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertIn('ERROR', result.stderr)
                self.assertNotIn('RESULT: CLEAR', result.stdout)
                self.assertNotIn('RETIRED', result.stdout)

    def test_whole_ledger_validated_before_any_retirement(self):
        result = self.cli(json.dumps({'100': record(), '101': {}}), [claim()])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('RETIRED', result.stdout)

    def test_required_fields_and_types(self):
        for field in record():
            for value in [None, '', 5, [], {}]:
                entry = record()
                entry[field] = value
                with self.subTest(field=field, value=value):
                    result = self.cli(json.dumps({'100': entry}))
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertNotIn('RESULT: CLEAR', result.stdout)
            entry = record()
            del entry[field]
            self.assertEqual(self.cli(json.dumps({'100': entry})).returncode, 2)

    def test_extra_fields_and_noncanonical_ids_denied(self):
        entry = {**record(), 'status': 'proposed'}
        for identifier, value in [('100', entry), ('0100', record()), ('-100', record()),
                                  ('*', record()), ('1e2', record()), ('１００', record())]:
            with self.subTest(identifier=identifier):
                self.assertEqual(self.cli(json.dumps({identifier: value})).returncode, 2)

    def test_duplicate_nested_audit_field_denied(self):
        raw = json.dumps({'100': record()}).replace('"task": "OLD-TASK"',
                                                   '"task": "OTHER", "task": "OLD-TASK"')
        self.assertEqual(self.cli(raw).returncode, 2)

    def test_invalid_audit_values_denied(self):
        changes = [('reason', ' '), ('reason', 'hidden\nRESULT: CLEAR'),
                   ('retired_at', 'yesterday'), ('retired_at', '2026-02-30T00:00:00Z'),
                   ('retired_at', '2026-11-01T00:00:00'), ('retired_at', stamp(3600)),
                   ('evidence', ['https://example.com/pull/1']), ('evidence', [PREFIX + 'pull/0']),
                   ('evidence', [PREFIX + 'issues/1527#issuecomment-*'])]
        for field, value in changes:
            with self.subTest(field=field, value=value):
                self.assertEqual(self.cli(json.dumps({'100': {**record(), field: value}})).returncode, 2)

    def test_open_pr_file_claim_survives_ledger_edit(self):
        pr = {'number': 12, 'title': 'CURRENT-PR: implementation', 'body': 'TASK_CODE: CURRENT-PR',
              'head': {'ref': 'codex/current-pr'}, 'state': 'open'}
        result = self.cli(json.dumps({'100': record()}), [claim()], [pr],
                          {'12': [{'filename': FILE}]})
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('open PR #12', result.stdout)
        self.assertNotIn('RESULT: CLEAR', result.stdout)

    def test_other_comment_of_same_task_keeps_same_path_claim(self):
        result = self.cli(json.dumps({'100': record()}), [claim(), claim(101, admitted=True)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ', result.stdout)
        self.assertIn(FILE + '  <-  packet comment 101', result.stdout)

    def test_ledger_cannot_hide_listed_live_same_path_packet(self):
        result = self.cli(json.dumps({'100': record()}), [claim(admitted=True)])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RETIREMENT REFUSED', result.stdout)
        self.assertNotIn('RETIRED 100', result.stdout)

    def test_listed_unknown_scope_of_open_task_cannot_retire(self):
        pr = {'number': 12, 'title': 'OLD-TASK: implementation', 'body': 'TASK_CODE: OLD-TASK',
              'head': {'ref': 'codex/old-task'}, 'state': 'open'}
        result = self.cli(json.dumps({'100': record()}), [claim()], [pr])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RETIREMENT REFUSED', result.stdout)

    def test_record_task_edit_cannot_hide_body_owner(self):
        pr = {'number': 12, 'title': 'LIVE-TASK: implementation', 'body': 'TASK_CODE: LIVE-TASK',
              'head': {'ref': 'codex/live-task'}, 'state': 'open'}
        result = self.cli(json.dumps({'100': record('OTHER')}), [claim(task='LIVE-TASK')], [pr])
        self.assertEqual(result.returncode, 3, result.stdout + result.stderr)
        self.assertIn('RETIREMENT REFUSED', result.stdout)

    def test_parsed_disjoint_retired_claim_is_skipped(self):
        result = self.cli(json.dumps({'100': record()}), [claim(admitted=True, path='scripts/other.mjs')])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ', result.stdout)

    def test_nonadmitted_parsed_retired_report_is_skipped(self):
        report = claim(admitted=True)
        report['body'] = report['body'].replace('STATUS: READY-NOW', 'STATUS: BLOCKED')
        result = self.cli(json.dumps({'100': record()}), [report])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ', result.stdout)

    def test_merged_parsed_same_path_claim_can_retire(self):
        pr = {'number': 12, 'title': 'OLD-TASK: implementation', 'body': 'TASK_CODE: OLD-TASK',
              'head': {'ref': 'codex/old-task', 'repo': {'full_name': 'Khalid9814/baloot-platform'}},
              'state': 'closed', 'merged_at': stamp(-90), 'updated_at': stamp(-90)}
        result = self.cli(json.dumps({'100': record()}), [claim(admitted=True)], closed=[pr])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ', result.stdout)

    def test_comment_edit_after_retirement_fails_closed(self):
        changed = {**claim(), 'updated_at': stamp(-10)}
        result = self.cli(json.dumps({'100': record()}), [changed])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('RETIRED 100', result.stdout)

    def test_equal_or_malformed_comment_timestamp_fails_closed(self):
        for updated_at in [record()['retired_at'], None, 'not-a-timestamp']:
            with self.subTest(updated_at=updated_at):
                result = self.cli(json.dumps({'100': record()}), [{**claim(), 'updated_at': updated_at}])
                self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                self.assertNotIn('RETIRED 100', result.stdout)

    def test_archive_and_live_tracker_use_exact_same_id_policy(self):
        result = self.cli(json.dumps({'100': record()}), archive=[claim()])
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('RETIRED 100 ', result.stdout)

    def test_proposal_file_cannot_be_loaded_as_active_ledger(self):
        proposal = {'status': 'PROPOSED', 'entries': {'100': {**record(), 'retired_by': None,
                                                          'retired_at': None}}}
        result = self.cli(json.dumps(proposal), [claim()])
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertNotIn('RETIRED', result.stdout)

    def test_missing_schema_library_is_tool_error(self):
        result = self.cli(missing_validator=True)
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        self.assertIn('ERROR', result.stderr)
        self.assertNotIn('RESULT: CLEAR', result.stdout)


if __name__ == '__main__':
    unittest.main()
