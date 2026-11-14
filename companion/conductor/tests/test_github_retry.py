"""Exercise retry admission with a real fake gh process and isolated cycles."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from common import ClosedError
from conductor import load_config
from dispatcher import dispatch
from github_io import GitHub
import test_cycle as cycle_fixture


FAKE_GH = '''#!/usr/bin/env python3
import json, os, sys, time
from pathlib import Path
p = Path(os.environ['FAKE_GH_STATE'])
s = json.loads(p.read_text())
i = len(s['calls'])
s['calls'].append(time.monotonic())
p.write_text(json.dumps(s))
step = s['steps'][min(i, len(s['steps']) - 1)]
sys.stdout.write(step.get('before_stdout', ''))
sys.stderr.write(step.get('before_stderr', ''))
sys.stdout.flush()
sys.stderr.flush()
time.sleep(step.get('sleep', 0))
sys.stdout.write(step.get('stdout', ''))
sys.stderr.write(step.get('stderr', ''))
sys.exit(step.get('exit', 0))
'''


def response(status, message, *, retry_after=None, remaining=None, stdout='{}'):
    headers = f'< HTTP/2.0 {status} error\n'
    if retry_after is not None:
        headers += f'< Retry-After: {retry_after}\n'
    if remaining is not None:
        headers += f'< X-Ratelimit-Remaining: {remaining}\n'
    return {'exit': 1, 'stdout': stdout,
            'stderr': f'* Request at fixture\n{headers}* Request took 1ms\ngh: {message} (HTTP {status})\n'}


class RetryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)
        executable = self.path / 'gh'
        executable.write_text(FAKE_GH)
        executable.chmod(0o755)
        self.state = self.path / 'fake-gh.json'
        self.env = patch.dict(os.environ, {'PATH': str(self.path) + os.pathsep + os.environ['PATH'],
                                           'FAKE_GH_STATE': str(self.state)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.addCleanup(self.tmp.cleanup)
        self.api = GitHub(load_config(ROOT))
        self.api.timeout = 4

    def scenario(self, *steps):
        self.state.write_text(json.dumps({'steps': steps, 'calls': []}))

    def calls(self):
        return json.loads(self.state.read_text())['calls']

    def cycle_with_read(self):
        fixture = cycle_fixture.CycleTests('test_api_error_fail_closed')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        fixture.inventory['free'] = {'khalidWorks': 0, 'sknana': 0}
        outer = self

        class ReadThroughFake(cycle_fixture.FakeGitHub):
            def collect(self):
                outer.api.get('fixture')
                return super().collect()

        fixture.api = ReadThroughFake()
        # Ensure neither an earlier failure nor a prior cache can masquerade as a fresh observation.
        (fixture.directory / 'state.json').write_text(json.dumps({'last_mode': 'FAIL CLOSED'}))
        code, report = fixture.run_cycle(roadmap_fn=lambda *a, **k: 'fixture publication')
        state = json.loads((fixture.directory / 'state.json').read_text())
        return fixture, code, report, state

    def test_transient_then_success_makes_the_same_cycle_live(self):
        self.scenario(response(503, 'Service Unavailable'), {'stdout': '{"fresh":true}'})
        fixture, code, report, state = self.cycle_with_read()
        self.assertEqual((code, state['last_mode']), (0, 'LIVE'))
        self.assertIn('LIVE', report)
        self.assertEqual(len(self.calls()), 2)
        self.assertNotIn('HELD (conductor observation failed', dispatch(fixture.directory, runner=lambda *a, **k: None))

    def test_persistent_transient_fails_closed_and_dispatcher_holds(self):
        self.scenario(response(503, 'Service Unavailable', stdout='{"fresh":true}'))
        started = time.monotonic()
        fixture, code, report, state = self.cycle_with_read()
        self.assertEqual((code, state['last_mode']), (2, 'FAIL CLOSED'))
        self.assertIn('FAIL CLOSED', report)
        self.assertIn('HELD', dispatch(fixture.directory))
        self.assertEqual(len(self.calls()), 3)
        self.assertLess(time.monotonic() - started, 30)

    def test_all_4xx_and_unknown_errors_fail_closed_without_retry(self):
        for status in (400, 401, 403, 404, 408, 422, 429):
            with self.subTest(status=status):
                # A transient-looking body and Retry-After never override the 4xx ban.
                self.scenario(response(status, 'secondary rate limit; temporarily unavailable; connection reset by peer', retry_after=1),
                              {'stdout': '{}'})
                fixture, code, _, state = self.cycle_with_read()
                self.assertEqual((code, state['last_mode']), (2, 'FAIL CLOSED'))
                self.assertIn('HELD', dispatch(fixture.directory))
                self.assertEqual(len(self.calls()), 1)
        self.scenario({'exit': 1, 'stderr': 'gh: unknown failure\n'}, {'stdout': '{}'})
        with self.assertRaises(ClosedError):
            self.api.get('fixture')
        self.assertEqual(len(self.calls()), 1)
        for message in ('Service temporarily unavailable', 'connection reset by peer'):
            self.scenario(response(403, message), {'stdout': '{}'})
            with self.assertRaises(ClosedError):
                self.api.get('fixture')
            self.assertEqual(len(self.calls()), 1)
        self.scenario({'exit': 1, 'stderr': 'HTTP 403: connection reset by peer\n'}, {'stdout': '{}'})
        with self.assertRaises(ClosedError):
            self.api.get('fixture')
        self.assertEqual(len(self.calls()), 1)

    def test_conflicting_4xx_diagnostic_cannot_be_overridden_by_5xx_header(self):
        self.scenario({'exit': 1, 'stderr': '* Request at fixture\n< HTTP/2.0 503 error\n'
                       '* Request took 1ms\ngh: forbidden (HTTP 403)\n'}, {'stdout': '{}'})
        with self.assertRaises(ClosedError):
            self.api.get('fixture')
        self.assertEqual(len(self.calls()), 1)

    def test_explicit_transient_error_classes_retry(self):
        errors = [response(status, 'server failure') for status in (500, 501, 502, 503, 504, 599)]
        errors += [
            {'exit': 1, 'stderr': 'HTTP 503\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": read: connection reset by peer\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": ECONNRESET\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": context deadline exceeded\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": i/o timeout\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": ETIMEDOUT\n'},
            {'exit': 1, 'stderr': 'Get "https://api.github.test/": Client.Timeout exceeded while awaiting headers\n'},
            {'exit': 1, 'stderr': 'gh: GitHub is temporarily unavailable\n'},
            {'exit': 1, 'stderr': 'gh: authentication service temporarily unavailable\n'},
        ]
        for failure in errors:
            with self.subTest(failure=failure):
                self.scenario(failure, {'stdout': '{"new":1}'})
                self.assertEqual(self.api.get('fixture'), {'new': 1})
                self.assertEqual(len(self.calls()), 2)

    def test_subprocess_timeout_retries_and_is_bounded(self):
        self.api.timeout = .4
        self.scenario({'sleep': 2, 'stdout': '{"stale":true}'}, {'stdout': '{"fresh":true}'})
        started = time.monotonic()
        self.assertEqual(self.api.get('fixture'), {'fresh': True})
        self.assertEqual(len(self.calls()), 2)
        self.assertLess(time.monotonic() - started, 5)

    def test_healthy_slow_paginated_read_keeps_its_fresh_result(self):
        self.api.timeout = 45
        self.scenario({'sleep': 14, 'stdout': '[[{"fresh":true}]]'},
                      {'exit': 1, 'stderr': 'gh: unexpected second attempt\n'})
        self.assertEqual(self.api.items('fixture'), [{'fresh': True}])
        self.assertEqual(len(self.calls()), 1)

    def test_full_configured_timeout_budget_stays_below_30_seconds(self):
        self.api.timeout = 45
        self.scenario({'sleep': 60})
        started = time.monotonic()
        with self.assertRaises(ClosedError):
            self.api.get('fixture')
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(len(self.calls()), 2)
        self.assertLessEqual(len(self.calls()), 3)
        self.assertLess(elapsed, 30)

    def test_timeout_after_4xx_headers_is_never_retried(self):
        self.api.timeout = .4
        self.scenario({'sleep': 2, 'before_stdout': '{"partial":true}',
                       'before_stderr': '* Request at fixture\n< HTTP/2.0 403 Forbidden\n'},
                      {'stdout': '{}'})
        with self.assertRaises(ClosedError):
            self.api.get('fixture')
        self.assertEqual(len(self.calls()), 1)

    def test_malformed_or_graphql_partial_json_fails_without_retry(self):
        for payload in ('{"broken":', '{"data":{"partial":true},"errors":[{"message":"bad"}]}'):
            with self.subTest(payload=payload):
                self.scenario({'stdout': payload}, {'stdout': '{}'})
                _, code, report, state = self.cycle_with_read()
                self.assertEqual((code, state['last_mode']), (2, 'FAIL CLOSED'))
                self.assertIn('FAIL CLOSED', report)
                self.assertEqual(len(self.calls()), 1)

    def test_paginated_retry_discards_every_part_of_failed_output(self):
        self.scenario(response(502, 'Bad Gateway', stdout='[[{"stale":true}]]'),
                      {'stdout': '[[{"fresh":true}]]'})
        self.assertEqual(self.api.items('fixture'), [{'fresh': True}])
        self.assertEqual(len(self.calls()), 2)

    def test_prior_page_text_mentioning_4xx_does_not_mask_later_5xx(self):
        failure = response(503, 'Service Unavailable', stdout='[[{"stale":true}]]')
        failure['stderr'] = ('* Request at first\n< HTTP/2.0 200 OK\n'
                             '{"comment":"HTTP 403"}\n* Request took 1ms\n' + failure['stderr'])
        self.scenario(failure, {'stdout': '[[{"fresh":true}]]'})
        self.assertEqual(self.api.items('fixture'), [{'fresh': True}])
        self.assertEqual(len(self.calls()), 2)

    def test_retry_after_is_honored_for_200_graphql_secondary_limit(self):
        good = {'data': {'repository': {'pullRequest': {'reviewThreads': {
            'pageInfo': {'hasNextPage': False, 'endCursor': None}, 'nodes': []}}}}}
        self.scenario(response(200, 'secondary rate limit', retry_after=1, remaining=100,
                               stdout='{"data":{"partial":true},"errors":[{"message":"secondary rate limit"}]}'),
                      {'stdout': json.dumps(good)})
        self.assertEqual(self.api.threads(42), [])
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertGreaterEqual(calls[1] - calls[0], 1)
        self.assertLess(calls[1] - calls[0], 5)

    def test_retry_after_is_honored_for_server_error(self):
        self.scenario(response(503, 'Service Unavailable', retry_after=1), {'stdout': '{}'})
        self.assertEqual(self.api.get('fixture'), {})
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        self.assertGreaterEqual(calls[1] - calls[0], 1)

    def test_unusable_or_excessive_retry_after_and_primary_limit_fail_closed(self):
        for failure in (
            response(200, 'secondary rate limit'),
            response(200, 'secondary rate limit', retry_after='garbage'),
            response(200, 'secondary rate limit', retry_after=''),
            response(200, 'secondary rate limit', retry_after=100),
            response(200, 'secondary rate limit', retry_after=0, remaining=0),
            response(503, 'unavailable', retry_after=100),
            response(503, 'unavailable', retry_after=''),
        ):
            with self.subTest(failure=failure):
                self.scenario(failure, {'stdout': '{}'})
                with self.assertRaises(ClosedError):
                    self.api.get('fixture')
                self.assertEqual(len(self.calls()), 1)

    def test_graphql_secondary_limit_requires_a_valid_bounded_retry_after(self):
        for failure in (
            response(200, 'secondary rate limit'),
            response(200, 'secondary rate limit', retry_after='garbage'),
            response(200, 'secondary rate limit', retry_after=''),
            response(200, 'secondary rate limit', retry_after=100),
            response(200, 'secondary rate limit', retry_after=0, remaining=0),
            response(200, 'secondary rate limit', retry_after=0, remaining='unknown'),
        ):
            with self.subTest(failure=failure):
                self.scenario(failure, {'stdout': '{}'})
                with self.assertRaises(ClosedError):
                    self.api.threads(42)
                self.assertEqual(len(self.calls()), 1)

    def test_transient_words_inside_an_auth_error_are_not_transient_evidence(self):
        for message in ('authorization is temporarily unavailable',
                        'bad credentials; connection reset by peer',
                        'permission denied; context deadline exceeded',
                        'authentication failed; service temporarily unavailable'):
            with self.subTest(message=message):
                self.scenario({'exit': 1, 'stderr': 'gh: ' + message + '\n'}, {'stdout': '{}'})
                with self.assertRaises(ClosedError):
                    self.api.get('fixture')
                self.assertEqual(len(self.calls()), 1)

    def test_failure_diagnostics_never_expose_raw_output(self):
        self.scenario(response(503, 'Service Unavailable', retry_after=100,
                               stdout='sensitive-fixture-output'))
        with self.assertRaises(ClosedError) as raised:
            self.api.get('fixture')
        self.assertNotIn('sensitive-fixture-output', str(raised.exception))
        self.assertNotIn('Service Unavailable', str(raised.exception))

    def test_mutations_are_never_retried_after_ambiguous_failure(self):
        for method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            with self.subTest(method=method):
                self.scenario(response(503, 'Service Unavailable'), {'stdout': '{}'})
                with self.assertRaises(ClosedError):
                    self.api._run(['--method', method, 'fixture'], 'fixture', '{}')
                self.assertEqual(len(self.calls()), 1)


if __name__ == '__main__':
    unittest.main()
