"""Operation identity is retained when polling reaps a failed worker."""
import json
from concurrent.futures import Future, wait
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import test_owner_telegram as fixture
import owner_telegram as tg


class OperationFailureAudit(unittest.TestCase):
    def setUp(self):
        self.f = fixture.Telegram()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.addCleanup(self.cleanup_executor)

    def cleanup_executor(self):
        executor = self.f.bridge.executor
        if executor is not None:
            executor.shutdown(wait=True)
            self.f.bridge.executor = None

    def seed_question(self):
        data = self.f.bridge.load()
        data['questions']['q1'] = {
            'id': 'q1',
            'status': 'answered',
            'completion_pending': True,
            'chat_id': 123,
        }
        self.f.bridge.save(data)

    def audit_row(self):
        path = self.f.state / 'owner-telegram.audit.jsonl'
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        return next(row for row in rows if row.get('reason') == 'operation-recovery')

    def assert_operation_row(self, section, key, phase):
        row = self.audit_row()
        row.pop('ts')
        self.assertEqual(row, {
            'event': 'refused',
            'reason': 'operation-recovery',
            'operation_section': section,
            'operation_key': key,
            'operation_phase': phase,
        })

    def test_dispatch_reap_row_names_section_key_phase(self):
        self.seed_question()
        with patch.object(tg.Bridge, 'complete', side_effect=OSError):
            future = self.f.bridge.dispatch_operations(wait=False)[0]
            wait([future])
            self.f.bridge.dispatch_operations(wait=False)
        self.assert_operation_row('questions', 'q1', 'completion')

    def test_poll_once_reap_row_names_section_key_phase(self):
        self.seed_question()
        self.f.transport.updates = []
        with patch.object(tg.Bridge, 'complete', side_effect=OSError):
            future = self.f.bridge.dispatch_operations(wait=False)[0]
            wait([future])
            self.f.bridge.poll_once(wait=False)
        self.assert_operation_row('questions', 'q1', 'completion')

    def test_unknown_phase_for_invalid_missing_or_unreadable_row(self):
        for case in ('invalid', 'missing', 'unreadable'):
            with self.subTest(case=case):
                if case == 'invalid':
                    self.f.bridge.store.write_text(json.dumps({
                        'questions': {'q1': {
                            'phase': 'bogus',
                            'status': 'answered',
                            'completion_pending': False,
                            'question': 'S1 approve?',
                        }},
                    }))
                elif case == 'missing':
                    future = Future()
                    future.set_exception(OSError())
                    self.f.bridge.futures[('questions', 'gone')] = future
                else:
                    self.f.bridge.store.write_text('{')
                    future = Future()
                    future.set_exception(OSError())
                    self.f.bridge.futures[('questions', 'q1')] = future
                if case == 'invalid':
                    future = Future()
                    future.set_exception(OSError())
                    self.f.bridge.futures[('questions', 'q1')] = future
                if case == 'unreadable':
                    with self.assertRaises(ValueError):
                        self.f.bridge.dispatch_operations(wait=False)
                else:
                    self.f.bridge.dispatch_operations(wait=False)
                self.assertEqual(self.audit_row()['operation_phase'], 'unknown')

    def test_non_operation_future_row_unchanged(self):
        future = Future()
        future.set_exception(OSError())
        self.f.bridge.futures[('ask-stopped', 7)] = future
        self.f.transport.updates = []
        self.f.bridge.poll_once(wait=False)
        row = self.audit_row()
        row.pop('ts')
        self.assertEqual(row, {
            'event': 'refused',
            'reason': 'operation-recovery',
        })
