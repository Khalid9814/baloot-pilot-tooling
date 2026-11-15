"""Only a full current source-bound record short-circuits measurement transport."""
from unittest.mock import Mock
import unittest
from sup.tests import test_scope_child_transport as child_fixture


class ScopeCurrentRecordTransport(unittest.TestCase):
    def fixture(self):
        f=child_fixture.ScopeChildTransport();f.setUp();self.addCleanup(f.doCleanups);return f

    def test_valid_exact_current_record_skips_child_without_treating_metadata_as_proof(self):
        f=self.fixture();f.selected=f.measure();f.row=next(s for s in f.selected['slices'] if s['slice_id']=='CHILD')
        child=Mock(side_effect=AssertionError('current measurement must not launch a child'))
        self.assertIsNone(f.hook(child));child.assert_not_called()
        self.assertEqual(f.calls,['discover','measure','review-codex','review-claude'])
        # The same metadata does not survive changed artifact bytes.
        record=f.row['scope_measurement'];path=f.state/'plan-scope-artifacts'/(record['evidence_sha256']+'.json')
        path.write_bytes(path.read_bytes()+b' ')
        self.assertEqual(f.hook(child),1);child.assert_not_called()
        self.assertTrue(all(r['status']=='failed' for r in f.records()))

    def test_caller_metadata_without_a_verified_record_never_reports_completion(self):
        f=self.fixture();f.row=dict(f.row,scope_measurement=dict(base=f.f.base,evidence_sha256='f'*64))
        child=Mock();self.assertEqual(f.hook(child),1);child.assert_not_called()
        self.assertTrue(all(r['status']=='failed' for r in f.records()))
