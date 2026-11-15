"""Hosted CLI pending output remains supervised reconciliation, never installation."""
import json
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests import test_scope_cli_adapter as cli_fixture
from sup.tests import test_scope_split_renewal as split_fixture
from scope_production import waiting


class ScopeCliPartitionWait(AuthorityFixture):
    arguments=cli_fixture.ScopeCliAdapter.arguments
    synthetic=cli_fixture.ScopeCliAdapter.synthetic
    invoke=cli_fixture.ScopeCliAdapter.invoke
    subdivision=split_fixture.SplitRenewal.subdivision
    split_parent=split_fixture.SplitRenewal.split_parent

    def prepare(self):
        self.split_parent();self.path=self.state/'plan-scopes/CHILD.json';self.old=self.path.read_bytes()
        self.f.base='c'*40;self.bases.add(self.f.base)
        a=self.arguments();a.attempt_binding='a'*64;a.attempt_nonce='b'*32
        return a

    def test_actual_pending_cli_returns_typed_non_success_and_preserves_active_wrapper(self):
        a=self.prepare();self.assertEqual(self.invoke(a),76)
        self.assertEqual(self.path.read_bytes(),self.old);self.assertEqual(len(self.calls),8)
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        wait=json.loads(waiting.path(self.state,a.attempt_nonce).read_bytes())
        self.assertEqual(action['status'],'pending-partition')
        self.assertEqual(wait['kind'],'SCOPE_PARTITION_WAIT');self.assertEqual(wait['cause'],'partition-reconciliation')
        self.assertEqual(wait['pending'],action['pending']);self.assertEqual(wait['input_sha256'],a.attempt_binding)
        self.assertGreater(wait['next_due'],wait['created']);self.assertLessEqual(wait['next_due'],wait['created']+180)

    def test_pending_receipt_cannot_be_replayed_as_phase_backoff(self):
        a=self.prepare();self.assertEqual(self.invoke(a),76)
        wait=json.loads(waiting.path(self.state,a.attempt_nonce).read_bytes());now=wait['created']
        with self.assertRaisesRegex(ValueError,'identity differs'):
            waiting.consume(self.state,'CHILD',a.attempt_binding,a.attempt_nonce,now-1,now)
        actual=waiting.consume(self.state,'CHILD',a.attempt_binding,a.attempt_nonce,now-1,now,partition=True)
        self.assertEqual(actual,wait)
        with self.assertRaisesRegex(ValueError,'identity differs'):
            waiting.consume(self.state,'CHILD','f'*64,a.attempt_nonce,now-1,now,partition=True)

    def test_cached_pending_reconciliation_only_never_resamples_models(self):
        a=self.prepare();self.assertEqual(self.invoke(a),76);self.assertEqual(len(self.calls),8)
        a.reconcile_only=True;a.attempt_nonce='c'*32
        self.assertEqual(self.invoke(a),76);self.assertFalse(self.kwargs['allow_new'])
        self.assertEqual(len(self.calls),8);self.assertEqual(self.path.read_bytes(),self.old)

    def test_standalone_pending_is_non_success_even_without_outer_transport(self):
        a=self.prepare();a.attempt_binding=None;a.attempt_nonce=None
        self.assertEqual(self.invoke(a),76);self.assertEqual(self.path.read_bytes(),self.old)
        self.assertFalse((self.state/'plan-scope-waits').exists())

    def test_invalid_pending_transport_binding_is_local_refusal_without_installation(self):
        a=self.prepare();a.attempt_binding='invalid'
        self.assertEqual(self.invoke(a),1);self.assertEqual(self.path.read_bytes(),self.old)
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'local-refusal');self.assertEqual(len(self.calls),8)
