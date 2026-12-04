"""Regression coverage for Telegram release operation identity survivors."""
import json
import sys
import unittest
from unittest.mock import patch

from sup.tests import test_owner_telegram as owner_tests


class OperationIdentitySurvivors(unittest.TestCase):
    def setUp(self):
        self.fixture = owner_tests.Telegram()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.f = self.fixture

    def rows(self):
        path = self.f.state / 'owner-telegram.audit.jsonl'
        return [json.loads(line) for line in path.read_text().splitlines()]

    def test_module_loader_collects_only_local_tests(self):
        module_tests = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
        self.assertEqual(module_tests.countTestCases(), 3)

    def test_release_restores_previous_nested_audit_operation_id(self):
        request = self.f.scope_request()
        original_release = self.f.bridge.release
        observed = []

        def release(data, question, pr, operation):
            self.f.bridge.operation.audit_operation_id = 'outer-operation-id'
            original_release(data, question, pr, operation)
            observed.append(self.f.bridge.operation.audit_operation_id)

        def unhold(pr, binding):
            attempt = [row for row in self.rows() if row['event'] == 'release-attempt'][-1]
            self.assertEqual(self.f.bridge.operation.audit_operation_id, attempt['operation_id'])

        with patch.object(self.f.bridge, 'release', side_effect=release), \
                patch.object(self.f.bridge, 'unhold', side_effect=unhold):
            self.f.deliver(self.f.update(request))
        self.assertEqual(observed, ['outer-operation-id'])
        self.assertEqual(self.f.stored_question(request)['application'], 'applied')

    def test_recovery_keeps_non_applied_audit_row_legacy_shape(self):
        request = self.f.externally_released_continue()
        with patch.object(owner_tests.tg.Bridge, 'command',
                          side_effect=owner_tests.tg.Refused('GitHub unavailable')):
            for _ in range(3):
                self.f.bridge = self.f.make()
                self.f.bridge.poll_once()
        self.assertEqual(self.f.stored_question(request)['application'], 'release-unconfirmed')
        rows = [row for row in self.rows() if row['event'] == 'release-unconfirmed']
        self.assertEqual(len(rows), 1)
        row = dict(rows[0])
        row.pop('ts')
        self.assertEqual(row, dict(event='release-unconfirmed',
                                   line=self.f.stored_question(request)['receipt']['line'], pr=1726))
