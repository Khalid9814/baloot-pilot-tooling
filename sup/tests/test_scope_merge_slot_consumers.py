"""Hosted actual merge-slot ruleset/order/guard/reserve over measured plans."""
import contextlib
import io
import json
import os
from unittest.mock import patch
from sup.tests import test_scope_live_completion_routes as fixture
from sup.tests.scope_authority_fixture import AuthorityFixture
from agreement_producer_parts.source_routes import KEY
import merge_slot
import plan_completion


class ScopeMergeSlotConsumers(AuthorityFixture):
    setup_measured=fixture.ScopeLiveCompletionRoutes.setup_measured
    transport=fixture.ScopeLiveCompletionRoutes.transport

    def prepare(self):
        self.setup_measured();self.transport();self.observed=[]
        env=patch.dict(os.environ,PILOT_PLAN=str(self.plan_path));env.start();self.addCleanup(env.stop)
        original=plan_completion.live_completion
        def actual(*args,**kwargs):
            result=original(*args,**kwargs);self.observed.append(result);return result
        observer=patch.object(plan_completion,'live_completion',side_effect=actual)
        observer.start();self.addCleanup(observer.stop)
        self.row=dict(number=7,head='b'*40,diff='c'*64,task_code=self.unrelated,state='OPEN',
                      up_to_date=True,green=True,no_red=True,review_pass=True,prepared=True,held=False,
                      owner_merge=False,github=True,approved=False)
        self.args=['--state',str(self.state),'--repo',str(self.f.root),'--pr','7']

    def consumed(self):
        self.assertTrue(self.observed)
        for engine in self.observed:
            self.assertEqual(engine.plan,self.selected);self.assertIn(self.unrelated,engine.slices)
            routes=json.loads(engine.provider.inputs[KEY])
            self.assertEqual(routes['plan'],str(self.plan_path))
            self.assertEqual(routes['completions'],str(self.f.root/'plan-completions.tsv'))
            self.assertTrue(any('/plan-scope-proof-files/' in key for key in engine.provider.inputs))

    def test_real_ruleset_execution_handles_measured_sibling_without_inventing_execution(self):
        self.prepare();self.assertIsNone(merge_slot.ruleset_execution(self.state,self.f.root))
        self.consumed();self.assertTrue((self.state/'enforcement-plan-installed').exists())

    def test_real_order_and_guard_reach_durable_request_policy_after_full_scope(self):
        self.prepare()
        with patch.object(merge_slot,'collect',return_value=[self.row]),contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(merge_slot.main(['order',*self.args]),0)
            self.assertEqual(merge_slot.main(['guard',*self.args]),0)
        self.consumed();self.assertIsNone(json.loads((self.state/'owner-request.json').read_bytes())['active'])
        self.assertTrue((self.state/'merge-blockers.json').exists())

    def test_real_reservation_and_recollection_keep_bound_scope_before_publication(self):
        self.prepare();question=self.state/'question';question.write_text('Fixture publication boundary only\n')
        arguments=['reserve',*self.args,'--head',self.row['head'],'--base',self.f.base,'--diff',self.row['diff'],
                   '--outbox',str(self.state/'outbox'),'--question-file',str(question),
                   '--asked-marker',str(self.state/'asked'),'--wake','fixture-wake-not-executed']
        # External PR inventory and publication transport are bounded fixtures;
        # enforcement, Completion, Scope proof, Requests and mutex transaction run.
        with patch.object(merge_slot,'request_rows',return_value=[self.row]),\
             patch.object(merge_slot,'collect',return_value=[self.row]),\
             patch.object(merge_slot,'git',return_value=self.f.base),\
             patch('owner_requests.publish_question') as publication:
            self.assertEqual(merge_slot.main(arguments),0)
        self.consumed();self.assertGreaterEqual(len(self.observed),2)
        active=json.loads((self.state/'owner-request.json').read_bytes())['active']
        self.assertEqual((active['pr'],active['head'],active['kind']),(7,self.row['head'],'GITHUB-APPROVAL'))
        publication.assert_called_once();self.assertEqual(publication.call_args.args[1],question.read_text())

    def test_guard_refuses_revoked_owner_before_request_or_merge_authorization(self):
        self.prepare();self.e.seal(later='no')
        with patch.object(merge_slot,'collect',return_value=[self.row]),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(merge_slot.main(['guard',*self.args]),1)
        self.assertEqual(self.observed,[]);self.assertFalse((self.state/'owner-request.json').exists())
