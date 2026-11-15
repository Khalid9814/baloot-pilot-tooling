"""Hosted Stage4 source authority checks at prepare/effect/recovery boundaries."""
import contextlib
import unittest
from unittest.mock import patch
from sup.tests import test_scope_phase_authority as phase_fixture


class ScopePhaseSourceFields(unittest.TestCase):
    def test_current_approved_acceptance_url_change_after_prepare_blocks_effect_and_recovery(self):
        f=phase_fixture.ScopePhaseAuthority();f.setUp();self.addCleanup(f.doCleanups)
        first=f.e.save(71,dict(context='First approved acceptance source'))
        second=f.e.save(72,dict(context='Revised approved acceptance source'))
        f.e.child['acceptance']='Prove '+first['evidence_url'];f.e.seal()
        provider=f.provider(f.plan())
        with contextlib.contextmanager(f.prepare)(provider) as (models,raw):
            f.e.child['acceptance']='Prove '+second['evidence_url'];f.e.seal()
            with patch('isolate_parts.scope_runner.invoke') as boundary:
                with self.assertRaisesRegex(ValueError,'primary sources differ'):models.execute(raw,models.reservation_fd)
                with self.assertRaisesRegex(ValueError,'primary sources differ'):models.recover(raw)
                boundary.assert_not_called()


    def test_pinned_current_source_ref_bytes_drift_after_prepare_blocks_effect(self):
        f=phase_fixture.ScopePhaseAuthority();f.setUp();self.addCleanup(f.doCleanups)
        ref=f.e.save(73,dict(context='Exact reviewed source body'))
        f.e.child['source_refs']=[dict(source=ref['evidence_url'],sha256=ref['evidence_sha256'])];f.e.seal()
        provider=f.provider(f.plan())
        with contextlib.contextmanager(f.prepare)(provider) as (models,raw):
            f.e.artifacts[ref['evidence_url']]+=b' changed'
            with patch('isolate_parts.scope_runner.invoke') as boundary:
                with self.assertRaisesRegex(ValueError,'sha256 mismatch'):models.execute(raw,models.reservation_fd)
                boundary.assert_not_called()
