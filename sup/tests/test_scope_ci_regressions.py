"""Hosted legacy-schema and corrupt scope-attribution regressions; no bypasses."""
import copy
import unittest
from sup.tests import test_enforce_0c as fixture
from scope_production.contract import required
from plan_scope import effective_expected_files
from plan_overlays import apply


class ScopeCIRegressions(unittest.TestCase):
    def test_partial_legacy_intent_does_not_claim_modern_scope_readiness(self):
        intent=dict(slice_id='old-task',objective='historical agreement intent')
        self.assertFalse(required(intent))
        value=effective_expected_files(intent,None)
        self.assertIsNone(value['error']);self.assertIsNone(value['expected_files'])

    def test_modern_schema_and_open_entries_still_require_measured_scope(self):
        for row in (dict(slice_id='S',kind='PR'),dict(slice_id='S',expected_files=[]),
                    dict(slice_id='S',kind='PR',expected_files=[],expected_files_open=['detector']),
                    dict(slice_id='S',expected_files_open=['detector'])):
            with self.subTest(row=row):
                self.assertTrue(required(row))
                message=effective_expected_files(row,None)['error']
                self.assertIn('SCOPE_MEASUREMENT_REQUIRED',message)
                self.assertIn('EXPECTED_FILES',message)

    def test_corrupt_legacy_artifact_identity_only_attributes_failure_never_authorizes_paths(self):
        f=fixture.Core();f.setUp();self.addCleanup(f.doCleanups)
        row=fixture.slice_('S',kind='PR');plan=dict(slices=[row],_source_sha256='b'*64)
        ref=f.p.save('corrupt-scope',dict(slice_id='S',kind='SCOPE_RESOLUTION',expected_files=['unsafe.py']))
        f.p.save('corrupt-scope',dict(slice_id='S',kind='SCOPE_RESOLUTION',expected_files=['other.py']))
        f.p.scope_proposals=lambda:[dict(proposal=ref,reviews=[])]
        before=copy.deepcopy(plan);value=apply(plan,[],f.p)
        self.assertIn('scope_resolution_problem',value['slices'][0])
        self.assertEqual(value['slices'][0]['expected_files'],row['expected_files'])
        self.assertNotIn('scope_resolution',value['slices'][0]);self.assertEqual(plan,before)

    def test_unknown_malformed_scope_is_retained_as_unresolved_diagnostic(self):
        f=fixture.Core();f.setUp();self.addCleanup(f.doCleanups)
        plan=dict(slices=[fixture.slice_('S',kind='PR')],_source_sha256='b'*64)
        ref=f.p.save('unknown-scope',dict(slice_id='ABSENT',kind='SCOPE_RESOLUTION'))
        f.p.raw['unknown-scope']=b'{broken'
        f.p.scope_proposals=lambda:[dict(proposal=ref,reviews=[])]
        value=apply(plan,[],f.p)
        self.assertTrue(value['scope_resolution_problems'])
        self.assertEqual(value['slices'],plan['slices'])

    def test_malformed_wrapper_and_nonstring_identity_remain_unresolved(self):
        f=fixture.Core();f.setUp();self.addCleanup(f.doCleanups)
        plan=dict(slices=[fixture.slice_('S',kind='PR')],_source_sha256='b'*64)
        ref=f.p.save('bad-identity',dict(slice_id=['S'],kind='SCOPE_RESOLUTION'))
        for record in (None,[],dict(proposal=ref,reviews=[]),dict(proposal={'evidence_url':3})):
            with self.subTest(record=record):
                f.p.scope_proposals=lambda:[record]
                value=apply(plan,[],f.p)
                self.assertTrue(value['scope_resolution_problems'])
                self.assertEqual(value['slices'],plan['slices'])
