"""Hosted executable reconciliation adapter never turns pending JSON into authority."""
import json
import unittest
from unittest.mock import patch
from sup.tests import test_scope_partition_transport as fixture
from scope_production import cli


class ScopeReconcileCli(unittest.TestCase):
    def fixture(self):
        f=fixture.ScopePartitionTransport();f.setUp();self.addCleanup(f.doCleanups)
        child=f.transport();self.assertEqual(f.hook(child),76)
        action=json.loads((f.state/'plan-scope-actions/CHILD.json').read_bytes())
        f.cli_args.reconcile_partitions=f.state/'reconcile-input.json'
        f.cli_args.reconcile_partitions.write_text(json.dumps(dict(pending=action['pending'],supervisor_receipts=[])))
        return f

    def activate(self,f):
        f.observation()
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:f.now):
            return cli.reconcile(f.cli_args,f.plan())

    def test_missing_real_supervisor_replacements_cannot_activate_pending_proof(self):
        f=self.fixture()
        with patch('isolate_parts.scope_runner.invoke') as model,self.assertRaisesRegex(ValueError,'reconciliation is incomplete'):
            self.activate(f)
        model.assert_not_called();self.assertEqual(f.path.read_bytes(),f.old)

    def test_serialized_grant_or_effective_row_is_not_a_supported_reconcile_input(self):
        f=self.fixture();value=json.loads(f.cli_args.reconcile_partitions.read_bytes())
        value.update(approved=True,effective_slice=f.row)
        f.cli_args.reconcile_partitions.write_text(json.dumps(value))
        with self.assertRaisesRegex(ValueError,'requires pending and supervisor receipt references'):self.activate(f)
        self.assertEqual(f.path.read_bytes(),f.old)

    def test_current_product_base_change_refuses_before_any_active_publication(self):
        f=self.fixture();f.f.base='d'*40;f.bases.add(f.f.base)
        with self.assertRaisesRegex(ValueError,'trusted current base changed'):self.activate(f)
        self.assertEqual(f.path.read_bytes(),f.old)

    def test_current_owner_revocation_refuses_pending_reconciliation(self):
        f=self.fixture();f.e.seal(later='no')
        with self.assertRaises(ValueError):self.activate(f)
        self.assertEqual(f.path.read_bytes(),f.old)


    def test_real_record_cli_reports_pending_without_claiming_installation(self):
        from scope_production import contract
        from sup.tests.scope_cli_fixture import run
        f=self.fixture();action=json.loads((f.state/'plan-scope-actions/CHILD.json').read_bytes())
        provider=f.provider(f.plan());pending=contract.record_artifact(provider,action['pending'])
        record=contract.record_artifact(provider,pending['record'])
        path=f.state/'manual-record.json';path.write_text(json.dumps(record));f.observation()
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),patch('time.time',side_effect=lambda:f.now):
            rc,output=run(f,'--record',path,'--replace-digest',contract.sha(f.old))
        self.assertEqual(rc,76);self.assertEqual(json.loads(output)['status'],'pending-partition')
        self.assertEqual(json.loads(output)['pending'],action['pending'])
        self.assertEqual(f.path.read_bytes(),f.old);self.assertEqual(len(f.calls),8)
