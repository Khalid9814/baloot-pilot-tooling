import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from conductor import load_config
from pr_state import bot_review, classify, open_threads, required_checks, review_request

FIX = Path(__file__).parent / 'fixtures'
NOW = '2026-10-31T11:00:00Z'


class PRStateTests(unittest.TestCase):
    def setUp(self):
        self.config = load_config(ROOT)
        self.pr = json.loads((FIX / 'pr.json').read_text())

    def running(self, since='2026-10-31T09:00:00Z'):
        marker = json.loads((FIX / 'bot-running.json').read_text())
        self.pr['comments'][-1]['body'] = '<!-- codex-review-state:v1 ' + json.dumps(marker) + ' -->'
        self.pr['comments'][-1]['updated_at'] = since

    def test_state_classifications_from_fixture(self):
        for case in json.loads((FIX / 'state-cases.json').read_text()):
            with self.subTest(case=case['name']):
                self.setUp()
                name = case['name']
                if name == 'draft':
                    self.pr['draft'] = True
                elif name == 'missing':
                    self.pr['comments'].pop()
                elif name == 'stuck':
                    self.running()
                elif name == 'running':
                    self.pr['checks'][0].update(status='in_progress', conclusion=None)
                elif name == 'dirty':
                    self.pr['mergeable'] = False
                elif name == 'red':
                    self.pr['checks'][0]['conclusion'] = 'failure'
                elif name == 'stale':
                    self.pr['head']['sha'] = 'b' * 40
                self.assertEqual(classify(self.pr, {'gate': 15368}, self.config, NOW)['state'], case['expected'])

    def test_running_null_is_not_clean(self):
        self.running()
        self.assertEqual(bot_review(self.pr, self.config)['state'], 'running')

    def test_has_unresolved_overrides_sticky_findings(self):
        self.pr['comments'][-1]['body'] = self.pr['comments'][-1]['body'].replace('"has_any_findings": false', '"has_any_findings": true')
        self.assertEqual(bot_review(self.pr, self.config)['state'], 'clean')

    def test_latest_same_context_same_app_only(self):
        failure = copy.deepcopy(self.pr['checks'][0])
        failure.update(id=99, created_at='2026-10-31T08:00:00Z', started_at='2026-10-31T08:00:00Z', conclusion='failure')
        self.pr['checks'].append(failure)
        impostor = copy.deepcopy(failure)
        impostor.update(id=200, created_at='2026-10-31T10:00:00Z', started_at='2026-10-31T10:00:00Z', app={'id':999})
        self.pr['checks'].append(impostor)
        self.assertTrue(required_checks(self.pr, {'gate':15368})['green'])
        self.pr['checks'][0]['conclusion'] = 'skipped'
        self.assertFalse(required_checks(self.pr, {'gate':15368})['green'])

    def test_post_ready_old_failure_is_not_red_but_not_green(self):
        self.pr['checks'][0].update(created_at='2026-10-31T08:00:00Z', started_at='2026-10-31T08:00:00Z', conclusion='failure')
        result = required_checks(self.pr, {'gate':15368})
        self.assertEqual(result['failed'], [])
        self.assertFalse(result['green'])

    def test_newer_red_supersedes_green(self):
        new = copy.deepcopy(self.pr['checks'][0])
        new.update(id=102, created_at='2026-10-31T10:00:00Z', started_at='2026-10-31T10:00:00Z', conclusion='failure')
        self.pr['checks'].append(new)
        self.assertEqual(required_checks(self.pr, {'gate':15368})['failed'], ['gate'])

    def test_no_ready_event_no_authoritative_green(self):
        self.pr['timeline'] = []
        self.assertFalse(required_checks(self.pr, {'gate':15368})['green'])

    def test_real_rest_check_without_created_at_supported(self):
        self.pr['checks'][0].pop('created_at')
        self.assertTrue(required_checks(self.pr, {'gate':15368})['green'])

    def test_late_draft_run_never_supersedes_authoritative_ready_run(self):
        late = copy.deepcopy(self.pr['checks'][0])
        late.update(id=200, created_at='2026-10-31T10:00:00Z', started_at='2026-10-31T10:00:00Z',
                    workflow_created_at='2026-10-31T08:00:00Z', conclusion='failure')
        self.pr['checks'].append(late)
        self.assertTrue(required_checks(self.pr, {'gate':15368})['green'])

    def test_unknown_timestamp_not_green(self):
        self.pr['checks'][0].pop('created_at')
        self.pr['checks'][0]['started_at'] = None
        self.assertFalse(required_checks(self.pr, {'gate':15368})['green'])

    def test_unresolved_thread_and_missing_signature_block_merge(self):
        self.pr['threads'] = [{'id':'T','isResolved':False,'comments':{'nodes':[]}}]
        self.assertNotEqual(classify(self.pr, {'gate':15368}, self.config, NOW)['state'], 'MERGE_ELIGIBLE')
        self.pr['threads'] = []
        self.pr['comments'][1]['signature_valid'] = False
        self.assertNotEqual(classify(self.pr, {'gate':15368}, self.config, NOW)['state'], 'MERGE_ELIGIBLE')

    def test_only_explicit_owner_deferred_threads_are_waived(self):
        thread = {'id':'T','isResolved':False,'comments':{'nodes':[{'body':'F1 owner-approved deferred to #1517','author':{'login':'Khalid9814'}}]}}
        self.pr['threads'] = [thread]
        self.assertEqual(open_threads(self.pr, self.config), [])
        thread['comments']['nodes'][0]['body'] = 'F1 deferred to #9999'
        self.assertEqual(open_threads(self.pr, self.config), ['T'])

    def test_stuck_threshold_strict_and_max_two_rerequests(self):
        self.running('2026-10-31T10:00:00Z')
        status = classify(self.pr, {'gate':15368}, self.config, NOW)
        self.assertIsNone(review_request(self.pr, status, self.config, {}, NOW))
        self.running('2026-10-31T09:59:59Z')
        status = classify(self.pr, {'gate':15368}, self.config, NOW)
        request = review_request(self.pr, status, self.config, {}, NOW)
        self.assertEqual(request['retry'], 0)
        state = {'bot_requests':{request['key']:{'count':3,'at':'2026-10-31T08:00:00Z'}}}
        self.assertIn('blocked', review_request(self.pr, status, self.config, state, NOW))
        state['bot_requests'][request['key']]['count'] = 2
        self.assertEqual(review_request(self.pr, status, self.config, state, NOW)['retry'], 2)

    def test_cooldown_and_no_pass_no_request(self):
        self.running()
        status = classify(self.pr, {'gate':15368}, self.config, NOW)
        state = {'bot_requests':{f'42:{"a"*40}':{'count':1,'at':'2026-10-31T10:30:00Z'}}}
        self.assertIsNone(review_request(self.pr, status, self.config, state, NOW))
        self.pr['comments'] = self.pr['comments'][2:]
        status = classify(self.pr, {'gate':15368}, self.config, NOW)
        self.assertIsNone(review_request(self.pr, status, self.config, {}, NOW))


if __name__ == '__main__':
    unittest.main()
