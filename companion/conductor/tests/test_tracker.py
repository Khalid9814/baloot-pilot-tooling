"""The live tracker and archive are one complete, ordered evidence stream."""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import ClosedError, stamp
from conductor import load_config
from dispositions import dispositioned, read_dispositions, record_disposition
from github_io import GitHub

FIXTURE = json.loads((ROOT / 'tests/fixtures/tracker-comments.json').read_text())


class TrackerTests(unittest.TestCase):
    def api(self, failure=None):
        api = GitHub(load_config(ROOT))
        api.calls = []

        def get(endpoint):
            if endpoint == 'rate_limit':
                return {'resources': {'core': {'remaining': 1000}}}
            if '/rulesets/' in endpoint:
                return {'rules': [{'type': 'required_status_checks', 'parameters': {
                    'required_status_checks': [{'context': 'gate', 'integration_id': 15368}]}}]}
            return {'number': 1517}

        def items(endpoint, key=None):
            api.calls.append(endpoint)
            for number in (1527, 929):
                if f'/issues/{number}/comments?' in endpoint:
                    if number == failure:
                        raise ClosedError('tracker fixture unavailable')
                    return copy.deepcopy(FIXTURE[str(number)])
            return []

        api.get, api.items = get, items
        return api

    def collect(self, api):
        with patch('github_io.Path.read_text', return_value='{}'):
            return api.collect()

    def test_collection_reads_both_newest_first_and_deduplicates(self):
        api = self.api()
        comments = self.collect(api)['supervisor_comments']
        self.assertEqual([c['id'] for c in comments], [153, 100, 152, 99])
        reads = [c for c in api.calls if '/issues/1527/' in c or '/issues/929/' in c]
        self.assertIn('/issues/1527/', reads[0])

    def test_either_tracker_read_error_prevents_a_partial_snapshot(self):
        for number in (1527, 929):
            with self.subTest(number=number), self.assertRaises(ClosedError):
                self.collect(self.api(failure=number))

    def test_result_links_on_both_issues_accept_only_later_trusted_decisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'task-result.md'
            for number in (1527, 929):
                for link in (f'https://github.com/Khalid9814/baloot-platform/issues/{number}#issuecomment-152',
                             f'#{number} c152'):
                    path.write_text('NEEDS-CLAUDE: ' + link + '\n')
                    os.utime(path, (stamp('2026-10-31T09:30:00Z').timestamp(),) * 2)
                    comment = copy.deepcopy(FIXTURE['1527'][1])
                    self.assertTrue(dispositioned('task', path, {}, {}, {}, [comment], 'Khalid9814'), link)
                    for change in ({'user': {'login': 'outsider'}}, {'created_at': '2026-10-31T09:00:00Z'},
                                   {'body': '**Supervisor decisions:** #1527 c999 answered.'}):
                        self.assertFalse(dispositioned('task', path, {}, {}, {}, [{**comment, **change}], 'Khalid9814'))

    def test_seed_dispositions_survive_new_records_without_format_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            seed = {'seed-task': {'at': '2026-10-31T01:00:00Z', 'by': 'seed', 'note': 'historical decision'}}
            (Path(tmp) / 'dispositions.json').write_text(json.dumps(seed))
            record_disposition(tmp, 'scope-new-task', 'new answer')
            self.assertEqual(read_dispositions(tmp)['seed-task'], seed['seed-task'])

    def test_malformed_comment_or_conflicting_duplicate_cannot_be_silently_omitted(self):
        from tracker import tracker_comments
        for change in ({'created_at': 'not-a-date'}, {'id': None}, {'body': None}):
            api = self.api()
            api.items = lambda endpoint: [{**FIXTURE['1527'][0], **change}]
            with self.assertRaises(ClosedError):
                tracker_comments(api)
        api = self.api()
        api.items = lambda endpoint: [FIXTURE['1527'][0], {**FIXTURE['1527'][0], 'body': 'conflicting evidence'}]
        with self.assertRaises(ClosedError):
            tracker_comments(api)


if __name__ == '__main__':
    unittest.main()
