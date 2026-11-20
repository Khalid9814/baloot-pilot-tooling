"""Scope release retry characterization through the real Bridge poller."""
import hashlib
import json
import sys
import unittest
from unittest.mock import patch

SUP = __import__('pathlib').Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as telegram
import pr_lifecycle
from sup.tests import test_owner_telegram as fixture


class ScopeReleaseRetry(unittest.TestCase):
    def setUp(self):
        self.f = fixture.Telegram()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_safe_scope_deferral_retries_same_release_identity(self):
        f = self.f
        request = f.scope_request()
        original = f.state/'ESCALATE-1726'
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        calls = []

        def boundary(pr, binding):
            calls.append((pr, dict(binding)))
            if len(calls) == 1:
                raise telegram.ReleaseDeferred('safe fixture deferral')

        with patch.object(f.bridge, 'unhold', side_effect=boundary):
            f.deliver(f.update(request))
            first = f.stored_question(request)
            journal = pr_lifecycle.release_record(f.state, 1726)
            self.assertEqual(first['application'], 'release-deferred')
            self.assertEqual(journal['phase'], 'prepared')
            self.assertEqual(journal['grant'], first['release_binding']['grant'])
            self.assertEqual(journal['operation'], 'scope')
            self.assertEqual(journal['handled'], 'ESCALATE-1726.handled-telegram-10')
            self.assertEqual(journal['escalation_sha256'], digest)
            self.assertEqual(first['release_binding']['escalation_sha256'], digest)
            self.assertTrue(original.exists())

            f.bridge.poll_once()

        final = f.stored_question(request)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0][0], 1726)
        self.assertEqual(calls[0][1]['operation'], 'scope')
        self.assertEqual(calls[0][1]['handled'], 'ESCALATE-1726.handled-telegram-10')
        self.assertEqual(calls[0][1]['escalation_sha256'], digest)
        self.assertEqual(final['release_binding'], first['release_binding'])
        self.assertEqual(final['application'], 'applied')
        self.assertFalse(original.exists())
        self.assertTrue((f.state/'ESCALATE-1726.handled-telegram-10').exists())
        self.assertEqual(pr_lifecycle.release_record(f.state, 1726)['phase'], 'completed')

    def test_scope_refusal_stays_terminal(self):
        f = self.f
        request = f.scope_request()
        reads = []
        original_command = f.bridge.command

        def reconciliation_read(args, **kwargs):
            if (args[:4] == ['gh', 'pr', 'view', '1726'] and
                    args[-2:] == ['--json', 'state,labels']):
                reads.append(list(args))
                # A closed PR with no labels cannot prove the release applied.
                return json.dumps({'state': 'CLOSED', 'labels': []})
            return original_command(args, **kwargs)

        with patch.object(f.bridge, 'unhold', side_effect=telegram.Refused('fixture refusal')) as boundary, \
                patch.object(f.bridge, 'command', side_effect=reconciliation_read):
            f.deliver(f.update(request))
            first = f.stored_question(request)
            first_journal = pr_lifecycle.release_record(f.state, 1726)
            self.assertEqual(first['application'], 'failed')
            self.assertNotIn('release_exit_code', first)
            self.assertEqual(first_journal['phase'], 'mutating')
            self.assertEqual(first['release_attempts'], 1)
            f.bridge.poll_once()

        boundary.assert_called_once()
        self.assertEqual(len(reads), 1)
        self.assertEqual(reads[0][3], '1726')
        question = f.stored_question(request)
        journal = pr_lifecycle.release_record(f.state, 1726)
        self.assertEqual(question['application'], 'release-unconfirmed')
        self.assertEqual(journal['phase'], 'mutating')
        self.assertEqual(question['release_attempts'], 1)
        self.assertTrue((f.state/'ESCALATE-1726').exists())
        self.assertNotEqual(question['application'], 'failed')


if __name__ == '__main__':
    unittest.main()
