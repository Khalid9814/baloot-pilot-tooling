"""Grant identity is retained on bound unhold audit rows."""
import json
import subprocess
import unittest
from unittest.mock import patch

import sup.tests.test_owner_telegram as owner_tests


class OwnerUnholdIdentity(unittest.TestCase):
    def setUp(self):
        self.fixture = owner_tests.Telegram()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture

    def rows(self):
        path = self.f.state/'owner-telegram.audit.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_bound_release_audit_correlates_grant_epoch_handled_and_update(self):
        request = self.f.defer_continue()
        with patch.object(owner_tests.tg.subprocess, 'run') as run:
            run.return_value = subprocess.CompletedProcess([], 0, '', 'fake unhold result')
            self.f.bridge.poll_once()

        rows = self.rows()
        attempt = [row for row in rows if row['event'] == 'release-attempt'][-1]
        result = [row for row in rows if row['event'] == 'unhold-result'][-1]
        question = self.f.stored_question(request)
        binding = question['release_binding']
        self.assertEqual((result['grant'], result['epoch'], result['handled']),
                         (binding['grant'], str(binding['epoch']), owner_tests.Path(question['handled']).name))
        self.assertEqual(attempt['update_id'], 10)
        self.assertIn(str(attempt['update_id']), result['handled'])
        self.assertEqual(attempt['attempt'], 2)

    def test_unbound_unhold_keeps_legacy_fields_and_deferred_exit(self):
        args = ['bash', str(owner_tests.tg.SUP/'unhold.sh'), '1726', 'needs-fix']
        with patch.object(owner_tests.tg.subprocess, 'run',
                          return_value=subprocess.CompletedProcess(args, 0, '', '')):
            self.f.bridge.command(args)
        row = self.rows()[-1]
        self.assertEqual(set(row), {'ts', 'event', 'pr', 'exit_code', 'stderr'})
        self.assertEqual({key: value for key, value in row.items() if key != 'ts'},
                         dict(event='unhold-result', pr=1726, exit_code=0, stderr=''))

        bound = args + ['g'*64, '1', 'ESCALATE-1726.handled-telegram-10', 'h'*64]
        with patch.object(owner_tests.tg.subprocess, 'run',
                          return_value=subprocess.CompletedProcess(bound, 3, '', 'deferred')):
            with self.assertRaises(owner_tests.tg.ReleaseDeferred):
                self.f.bridge.command(bound)

    def test_scope_binding_with_empty_epoch_is_audited_not_refused(self):
        # apply_scope() binds epoch='' and unhold() passes it as argv[5]; the audit must not parse it.
        scope = ['bash', str(owner_tests.tg.SUP/'unhold.sh'), '1726', 'needs-fix',
                 'g'*64, '', 'ESCALATE-1726.handled-telegram-11', 'h'*64, 'scope']
        with patch.object(owner_tests.tg.subprocess, 'run',
                          return_value=subprocess.CompletedProcess(scope, 0, '', '')):
            self.f.bridge.command(scope)
        row = self.rows()[-1]
        self.assertEqual((row['event'], row['grant'], row['epoch'], row['handled']),
                         ('unhold-result', 'g'*64, '', 'ESCALATE-1726.handled-telegram-11'))
