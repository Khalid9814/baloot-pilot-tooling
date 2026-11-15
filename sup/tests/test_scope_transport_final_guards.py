"""Hosted final transport identity and bounded reconciliation regressions."""
import json
import unittest
from unittest.mock import Mock
from sup.tests import test_scope_child_transport as transport_fixture
from sup.tests import test_scope_cli_adapter as cli_fixture


class ScopeTransportFinalGuards(unittest.TestCase):
    def fixture(self,kind=transport_fixture.ScopeChildTransport):
        value=kind();value.setUp();self.addCleanup(value.doCleanups);return value

    def test_older_option_receipt_cannot_override_later_semantic_refusal(self):
        f=self.fixture();child=Mock(return_value=1)
        self.assertEqual(f.hook(child),1);f.now+=61
        f.a.scope_config=f.state/'alternative-config.json';f.a.scope_config.write_text('{}')
        child.side_effect=f.semantic_child
        self.assertEqual(f.hook(child),2);self.assertEqual(child.call_count,2)
        f.a.scope_config=None;f.now+=10000
        self.assertEqual(f.hook(child),0)
        self.assertEqual(child.call_count,2)
        self.assertTrue(any(r['status']=='semantic-refusal' for r in f.records()))

    def test_exhausted_reconciliation_timeout_is_at_most_sixty_seconds(self):
        f=self.fixture();child=Mock(return_value=1)
        for number in range(1,4):
            self.assertEqual(f.hook(child),1);f.now+=60*number+1
        self.assertEqual(f.hook(child),0)
        self.assertEqual(child.call_count,4)
        self.assertIn('--reconcile-only',child.call_args.args[0])
        self.assertLessEqual(child.call_args.args[-1],60)
        self.assertTrue(all(r['attempt']==3 for r in f.records()))

    def test_moving_current_base_during_child_cannot_report_transport_success(self):
        f=self.fixture()
        def child(*args):
            f.measure();f.f.base='c'*40;f.bases.add(f.f.base);return 0
        self.assertEqual(f.hook(child),1)
        self.assertTrue(all(r['status']=='failed' for r in f.records()))
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude'])

    def test_standalone_cli_rechecks_current_base_after_production(self):
        f=self.fixture(cli_fixture.ScopeCliAdapter);a=f.arguments();model=f.model
        def moving(agent,stage,request):
            result=model(agent,stage,request)
            if stage=='review-claude':f.f.base='c'*40;f.bases.add(f.f.base)
            return result
        f.model=moving
        self.assertEqual(f.invoke(a),1)
        action=json.loads((f.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'local-refusal')
        self.assertIn('trusted current base changed',action['reason'])
        self.assertFalse((f.state/'plan-scopes/CHILD.json').exists())
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude'])
