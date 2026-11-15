"""Hosted connected typed chooser -> remedy -> real CLI -> refresh -> consumer."""
import json
import shutil
from unittest.mock import patch
from sup.tests.scope_journey_fixture import JourneyFixture
from agreement_producer_parts.task_context import verified_row
import agreement_producer as consumer
import agreement_sources as sources


class ScopeFullJourney(JourneyFixture):
    def request(self,report):
        return next(r for r in report['packet_requests'] if r['slice_id']=='CHILD')

    def test_typed_request_real_cli_catalog_installs_refreshes_consumes_and_replays(self):
        report=self.choose();self.assertEqual(self.request(report)['request'],'SCOPE_MEASUREMENT')
        self.assertEqual(self.tick(report),0);self.assertEqual(len(self.child_calls),1)
        self.assertEqual(self.cli_errors,[]);self.assertEqual(self.packet.read_bytes(),self.original)
        preflight=json.loads((self.state/'plan-start-override-status.json').read_bytes())
        self.assertEqual(preflight['plan_sha256'],self.f.digest)
        self.assertEqual(preflight['owner_decision'],'2026-11-12T00:00:05Z')
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])  # Seed only.
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'installed');self.assertEqual(action['base'],self.f.base)
        plan=self.plan();row,p,manifest,built=self.build(plan)
        self.assertEqual(built['objective_intent'],self.e.child['objective'])
        self.assertEqual(row['scope_measurement']['base'],self.f.base)
        self.e.generate(sid='CHILD',refresh=True)
        refreshed=json.loads((self.f.root/'agreement-inputs/CHILD.json').read_bytes())
        self.assertEqual(consumer.build_inputs(row,refreshed,self.f.base,p.owner.block,self.primary(p,'CHILD')),built)
        self.assertEqual((self.f.root/sources.V53_FILE).read_bytes(),self.f.raw)
        self.assertNotIn('scope-proof:',json.dumps(refreshed))
        self.assertEqual(self.packet.read_bytes(),self.original)
        # A stale typed request is handled without falling through to packet production.
        self.assertEqual(self.tick(report),0);self.assertEqual(len(self.child_calls),1)
        self.assertNotEqual(self.request(self.choose())['request'],'SCOPE_MEASUREMENT')
        from sup.tests.scope_debate_fixture import agreed
        row,p,installed,agreement,_=agreed(self,self,'CHILD')
        self.assertEqual((p.agreements/'CHILD/original-packet.md').read_bytes(),self.original)
        self.assertTrue(self.engine(self.plan(),p).generated(row))
        replay,saved=self.replay(p);shutil.rmtree(self.f.root)
        with patch('agreement_sources.read_regular',side_effect=AssertionError('live sources forbidden')):
            actual=verified_row(replay,'CHILD',self.f.base)
            self.assertEqual(actual,row)
            self.assertEqual(consumer.build_inputs(actual,refreshed,self.f.base,replay.owner.block,self.primary(replay,'CHILD')),built)
            import plan_agreement
            self.assertEqual(plan_agreement.check(replay,actual,installed,self.f.base)['packet_sha256'],agreement['packet_sha256'])
        self.assertTrue(any('/plan-scope-proof-files/' in key for key in replay.inputs))

    def test_main_moves_between_chooser_and_real_cli_refuses_without_install_or_packet_effect(self):
        report=self.choose()
        def move():self.f.base='c'*40;self.bases.add(self.f.base)
        self.before_cli=move
        self.assertEqual(self.tick(report),1);self.assertEqual(len(self.child_calls),1)
        self.assertTrue(any('trusted current' in e for e in self.cli_errors))
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())
        self.assertEqual(self.packet.read_bytes(),self.original)

    def test_new_approved_source_cannot_reuse_old_catalog_or_fall_back_to_model(self):
        self.f.files['docs/new-source.md']='New required source context.\n'
        self.e.child['notes']='Read repo:docs/new-source.md before measuring.'
        self.e.seal();self.start_authority()
        report=self.choose();self.assertEqual(self.request(report)['request'],'SCOPE_MEASUREMENT')
        self.assertEqual(self.tick(report),1);self.assertEqual(len(self.child_calls),1)
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertEqual(action['status'],'local-refusal')
        self.assertIn('no unique exact phase proof',action['reason'])
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
        self.assertEqual(self.packet.read_bytes(),self.original)

    def test_current_mini_revocation_at_real_cli_boundary_blocks_full_journey(self):
        report=self.choose()
        def revoke():self.e.seal(later='no');self.start_authority()
        self.before_cli=revoke
        self.assertEqual(self.tick(report),1);self.assertEqual(len(self.child_calls),1)
        self.assertTrue(self.cli_errors)
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
        self.assertFalse((self.f.root/'agreement-inputs/CHILD.json').exists())
        self.assertEqual(self.packet.read_bytes(),self.original)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])

    def test_catalog_member_tamper_never_falls_back_to_live_or_installs(self):
        catalog=json.loads(self.a.scope_proof_catalog.read_bytes())
        ref=catalog['proofs'][0];member=self.state/'plan-scope-artifacts'/(ref['evidence_sha256']+'.json')
        member.write_bytes(member.read_bytes()+b' tamper')
        self.assertEqual(self.tick(self.choose()),1)
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
        self.assertEqual(self.packet.read_bytes(),self.original)
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])
