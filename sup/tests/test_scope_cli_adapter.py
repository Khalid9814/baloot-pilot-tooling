"""Hosted CLI adapter unit tests; synthetic effects, real canonical authority."""
import contextlib
import io
import json
from types import SimpleNamespace
from unittest.mock import Mock,patch
from sup.tests.scope_authority_fixture import AuthorityFixture
from sup.tests.scope_transaction_fixture import FixtureEffects
from scope_production import cli
from agreement_producer_parts.source_routes import KEY


class ScopeCliAdapter(AuthorityFixture):
    def arguments(self):
        return SimpleNamespace(plan=self.f.root/'master-plan-v53.json',state=self.state,repo=self.f.root,
            completions=self.f.root/'plan-completions.tsv',ledger=self.f.root/'claude-ledger.md',
            chain=self.f.root/'owner-answers.chain.tsv',base=self.f.base,measure_slice='CHILD',
            config=None,proof_catalog=None,comment_command_json=None,reservation_fd=None,
            reconcile_only=False,attempt_binding=None,attempt_nonce=None)

    def synthetic(self,**kwargs):
        self.kwargs=kwargs
        effect=FixtureEffects(kwargs['provider'],self.model);effect.allow_new=kwargs['allow_new'];return effect

    def invoke(self,a):
        with patch.object(cli,'Models',side_effect=self.synthetic),contextlib.redirect_stdout(io.StringIO()):
            return cli.measured(a,self.plan(),None,self.state)

    def test_explicit_current_source_and_full_proof_install_cross_internal_adapter(self):
        a=self.arguments();self.assertEqual(self.invoke(a),0)
        routes=json.loads(self.kwargs['provider'].inputs[KEY])
        self.assertEqual(routes['tasks'],str(self.f.root));self.assertEqual(routes['ledger'],str(a.ledger))
        self.assertEqual(routes['chain'],str(a.chain));self.assertEqual(routes['plan'],str(a.plan))
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])
        outcome=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(outcome['status'],'installed');self.assertEqual(outcome['base'],self.f.base)

    def test_reconciliation_without_completed_proofs_emits_wait_and_never_effect(self):
        a=self.arguments();a.reconcile_only=True;a.attempt_binding='a'*64;a.attempt_nonce='b'*32
        self.assertEqual(self.invoke(a),75);self.assertEqual(self.calls,[])
        self.assertFalse(self.kwargs['allow_new'])
        wait=json.loads((self.state/'plan-scope-waits'/('b'*32+'.json')).read_bytes())
        self.assertEqual(wait['kind'],'SCOPE_CHILD_WAIT');self.assertEqual(wait['input_sha256'],'a'*64)

    def test_wrong_base_and_revoked_authority_fail_before_model_adapter(self):
        a=self.arguments();a.base='c'*40
        with patch.object(cli,'Models') as models,self.assertRaisesRegex(ValueError,'trusted current'):
            cli.measured(a,self.plan(),None,self.state)
        models.assert_not_called();a.base=self.f.base;plan=self.plan();self.e.seal(later='no')
        with patch.object(cli,'Models') as models,self.assertRaises(ValueError):cli.measured(a,plan,None,self.state)
        models.assert_not_called()

    def test_standalone_entry_runs_real_host_and_reservation_gate_before_measured(self):
        a=self.arguments()
        with patch.dict('os.environ',BALOOT_HOST='non-authoritative'),patch.object(cli,'measured') as measured,\
                self.assertRaisesRegex(ValueError,'authoritative remedy host'):cli.measure(a,self.plan())
        measured.assert_not_called()

    def test_capacity_wait_is_typed_and_cannot_reach_measured(self):
        from scope_production.phases import Deferred
        a=self.arguments();a.attempt_binding='a'*64;a.attempt_nonce='c'*32
        with patch.dict('os.environ',BALOOT_HOST='khalidWorks'),\
                patch('scope_production.admission.capacity',side_effect=Deferred('load changed',cause='capacity-wait')),\
                patch.object(cli,'measured') as measured,contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli.measure(a,self.plan()),75)
        measured.assert_not_called()
        wait=json.loads((self.state/'plan-scope-waits'/('c'*32+'.json')).read_bytes())
        self.assertEqual(wait['cause'],'capacity-wait')
