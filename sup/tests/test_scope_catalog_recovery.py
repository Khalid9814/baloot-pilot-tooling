"""Hosted real CLI catalog correction and current MINI reapproval without live fallback."""
import json
import time
from unittest.mock import patch
from sup.tests import scope_journey_fixture as fixture
from scope_production import contract,remedy


class ScopeCatalogRecovery(fixture.JourneyFixture):
    def invalid_catalog_then_correct(self,reapprove=False):
        report=self.choose();plan=self.plan()
        row=next(s for s in plan['slices'] if s['slice_id']=='CHILD')
        before=remedy.source_identity(plan,row,self.a,self.f.base)
        good=self.a.scope_proof_catalog.read_bytes()
        self.a.scope_proof_catalog.write_text(json.dumps(dict(version=1,kind='SCOPE_PROOF_CATALOG',proofs=[])))
        self.assertNotEqual(self.tick(report),0)
        self.assertEqual(len(self.child_calls),1)
        self.assertFalse((self.state/'plan-scopes/CHILD.json').exists())
        self.assertFalse((self.state/'plan-scope-measurements').exists())
        action=json.loads((self.state/'plan-scope-actions/CHILD.json').read_bytes())
        self.assertNotEqual(action['status'],'semantic-refusal')
        self.assertIn('four independently proven',action['reason'])
        records=[json.loads(p.read_bytes()) for p in (self.state/'plan-remedy-attempts').glob('*.json')]
        self.assertTrue(records);self.assertTrue(all(r['status']=='failed' and r['attempt']==1 for r in records))
        finished=max(r['finished'] for r in records)
        if reapprove:
            question='Approve mini-replan S1 sha256='+self.e.payload['digest']+'?'
            revoked='- 2026-11-12T00:00:06Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «no»'
            approved='- 2026-11-12T00:00:07Z OWNER chat S1 Question: «'+question+'» Answer verbatim: «yes»'
            self.e.ledger([*self.e.extra,revoked,approved])
            self.e.payload['owner']=dict(evidence_url='ledger:2026-11-12T00:00:07Z',evidence_sha256=contract.sha(approved.encode()))
            self.e.publish_completion()
            plan=self.plan();row=next(s for s in plan['slices'] if s['slice_id']=='CHILD')
            self.assertEqual(remedy.source_identity(plan,row,self.a,self.f.base),before)
        self.a.scope_proof_catalog.write_bytes(good)
        with patch.object(time,'time',return_value=finished+1):
            self.assertEqual(self.tick(self.choose()),0)
        self.assertTrue(all('--reconcile-only' in argv for argv in self.child_calls[1:]))  # no fresh attempt during backoff
        with patch.object(time,'time',return_value=finished+61):
            self.assertEqual(self.tick(self.choose()),0)
        self.assertEqual(sum('--reconcile-only' not in argv for argv in self.child_calls),2)
        self.assertTrue((self.state/'plan-scopes/CHILD.json').is_file())
        self.assertEqual(self.calls,['discover','measure','review-codex','review-claude'])  # synthetic seed only
        self.assertEqual(self.packet.read_bytes(),self.original)

    def test_same_path_catalog_correction_uses_second_bounded_attempt(self):
        self.invalid_catalog_then_correct()

    def test_current_mini_reapproval_same_source_does_not_preserve_false_dispute(self):
        self.invalid_catalog_then_correct(reapprove=True)
