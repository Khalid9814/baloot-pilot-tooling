"""Release audit rows share a stable identity and name their phase."""
import hashlib
import json
import subprocess
import unittest
from unittest.mock import patch

import sup.tests.test_owner_telegram as owner_tests


class OwnerTelegramOperationAudit(unittest.TestCase):
    def setUp(self):
        self.fixture = owner_tests.Telegram()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture

    def rows(self):
        path = self.f.state / 'owner-telegram.audit.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_retry_chain_keeps_one_identity_and_names_each_phase(self):
        request = self.f.defer_continue()
        args = ['bash', str(owner_tests.tg.SUP / 'unhold.sh'), '1726', 'needs-fix']
        with patch.object(owner_tests.tg.subprocess, 'run', side_effect=[
                subprocess.CompletedProcess(args, 3, '', 'wait'),
                subprocess.CompletedProcess(args, 0, '', '')]):
            self.f.bridge.poll_once()
            self.f.bridge.poll_once()
        rows = self.rows()
        attempts = [row for row in rows if row['event'] == 'release-attempt']
        results = [row for row in rows if row['event'] == 'unhold-result']
        applied = [row for row in rows if row['event'] == 'continue-applied'][-1]
        self.assertEqual([row['phase'] for row in attempts], ['attempt', 'attempt', 'attempt'])
        self.assertEqual([row['phase'] for row in results], ['deferred', 'unhold'])
        ids = [row['operation_id'] for row in attempts + results + [applied]]
        self.assertEqual(len(set(ids)), 1)
        self.assertRegex(ids[0], r'^[0-9a-f]{64}$')
        self.assertEqual(applied['phase'], 'completion')
        question = self.f.stored_question(request)
        self.assertEqual(attempts[-1]['update_id'], question['pending']['update_id'])
        identity = dict(question['release_binding'], operation='continue',
                        handled='ESCALATE-1726.handled-telegram-10', pr=1726,
                        repo=owner_tests.tg.REPO, update_id=question['pending']['update_id'])
        expected_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        self.assertEqual(ids[0], expected_id)

    def test_reconciled_completion_keeps_attempt_identity_and_names_completion(self):
        request = self.f.externally_released_continue()
        snapshot = json.dumps(dict(state='OPEN', labels=[dict(name='autopilot:needs-fix')]))
        with patch.object(owner_tests.tg.Bridge, 'command', return_value=snapshot), \
                patch.object(owner_tests.tg.Bridge, 'unhold') as release:
            self.f.bridge.poll_once()
        release.assert_not_called()
        rows = self.rows()
        attempts = [row for row in rows if row['event'] == 'release-attempt']
        completion = [row for row in rows if row['event'] == 'continue-applied'][-1]
        question = self.f.stored_question(request)
        pr = owner_tests.tg.continue_grant(question['question'])['pr']
        identity = dict(question['release_binding'], operation='continue',
                        handled=owner_tests.tg.Path(question['handled']).name, pr=pr,
                        repo=owner_tests.tg.REPO, update_id=question['pending']['update_id'])
        expected_id = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        self.assertEqual(completion['operation_id'], expected_id)
        self.assertEqual(completion['operation_id'], attempts[-1]['operation_id'])
        self.assertEqual(completion['phase'], 'completion')

    def test_refused_unhold_result_carries_identity_phase_and_legacy_rows_stay_bare(self):
        request = self.f.defer_continue()
        args = ['bash', str(owner_tests.tg.SUP / 'unhold.sh'), '1726', 'needs-fix']
        with patch.object(owner_tests.tg.subprocess, 'run',
                          return_value=subprocess.CompletedProcess(args, 2, '', 'boom')):
            data = self.f.bridge.load()
            q = data['questions'][request['id']]
            with self.assertRaises(owner_tests.tg.Refused):
                self.f.bridge.release(data, q, 1726, 'continue')
        result = [row for row in self.rows() if row['event'] == 'unhold-result'][-1]
        attempt = [row for row in self.rows() if row['event'] == 'release-attempt'][-1]
        self.assertEqual((result['phase'], result['stderr']), ('refused', 'boom'))
        self.assertEqual(result['operation_id'], attempt['operation_id'])
        with patch.object(owner_tests.tg.subprocess, 'run',
                          return_value=subprocess.CompletedProcess(args, 0, '', '')):
            self.f.bridge.command(args)
        self.assertEqual(set(self.rows()[-1]), {'ts', 'event', 'pr', 'exit_code', 'stderr'})

    def test_distinct_operations_have_distinct_identities(self):
        request = self.f.defer_continue()
        continue_attempt = [row for row in self.rows() if row['event'] == 'release-attempt'][-1]
        q = self.f.stored_question(request)
        continue_id = continue_attempt['operation_id']
        scope_id = hashlib.sha256(json.dumps(dict(
            q['release_binding'], operation='scope', handled=continue_attempt['generation'],
            release_generation=continue_attempt['generation'], pr=1726, repo=owner_tests.tg.REPO,
            update_id=q['pending']['update_id']), sort_keys=True).encode()).hexdigest()
        self.assertNotEqual(continue_id, scope_id)

    def test_identity_context_is_cleared_when_release_raises(self):
        request = self.f.defer_continue()
        with patch.object(self.f.bridge, 'unhold', side_effect=owner_tests.tg.Refused('blocked')):
            data = self.f.bridge.load()
            q = data['questions'][request['id']]
            with self.assertRaises(owner_tests.tg.Refused):
                self.f.bridge.release(data, q, 1726, 'continue')
        self.assertFalse(hasattr(self.f.bridge.operation, 'audit_operation_id'))
