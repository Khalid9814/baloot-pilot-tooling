"""Real current Owner declaration -> immutable store -> shared policy reader."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import merge_rollout_runtime_fixture as fixtures
from health_parts import merge_rollout_runtime as runtime,merge_rollout_store as store
from health_parts.merge_mode import effective_enforcement_mode,health_alert
from health_parts.merge_rollout_contract import encoded,question
import merge_independent


class RolloutPolicy(unittest.TestCase):
    def setUp(self):
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.f=fixtures.Fixture(temporary.name);self.addCleanup(self.f.close)

    def test_real_owner_stage_producer_store_and_gate_reader_are_connected(self):
        raw,receipt,identity=self.f.stage()
        pointer,row=store.current(self.f.state)
        self.assertEqual(row['proposal'],raw.decode())
        self.assertEqual(row['owner_receipt'],receipt)
        self.assertEqual(store.digest(encoded(row)),identity)
        self.assertIsNotNone(pointer)
        policy=effective_enforcement_mode(self.f.state,repo=self.f.repo,pr=7)
        self.assertFalse(policy['refused']);self.assertFalse(policy['required'])
        self.assertIn('bounded Owner-authorized',health_alert(policy)[1])
        self.assertFalse(merge_independent.completion_enforced(self.f.state,self.f.repo,7))
        self.assertFalse((self.f.state/'merge-record-activated').exists())

    def test_missing_and_legacy_strings_do_not_grant_any_window(self):
        for mode in (None,'staged'):
            if mode is not None:(self.f.state/'enforce-merge-record').write_text(mode)
            policy=effective_enforcement_mode(self.f.state,repo=self.f.repo,pr=7)
            self.assertTrue(policy['refused'])
            with self.assertRaisesRegex(ValueError,'declaration'):
                merge_independent.completion_enforced(self.f.state,self.f.repo,7)

    def test_wrong_actual_pr_or_repo_cannot_borrow_staging(self):
        self.f.stage();before=self.f.snapshot()
        for repo,pr in ((self.f.repo,8),(self.f.root/'foreign',7)):
            self.assertTrue(effective_enforcement_mode(self.f.state,repo=repo,pr=pr)['refused'])
        self.assertEqual(self.f.snapshot(),before)

    def test_current_identity_drift_expiry_and_revocation_hold_without_erasure(self):
        raw,_,_=self.f.stage();before=self.f.snapshot()
        original=copy.deepcopy(self.f.f.binding)
        for key,value in (('head','2'*40),('product_base','2'*40),('generation','2'*64),('host','another-host')):
            self.f.f.binding[key]=value
            self.assertTrue(effective_enforcement_mode(self.f.state)['refused'])
            self.f.f.binding=copy.deepcopy(original)
        self.f.f.now+=3600
        self.assertTrue(effective_enforcement_mode(self.f.state)['refused'])
        self.f.f.now-=3600
        self.f.f.append(question(raw),'لا',stamp='2026-11-15T00:01:30Z')
        self.assertTrue(effective_enforcement_mode(self.f.state)['refused'])
        self.assertEqual(self.f.snapshot(),before)

    def test_json_boolean_and_modified_record_never_become_authority(self):
        self.f.stage();_,row=store.current(self.f.state)
        root=store.directory(self.f.state)
        for change in (lambda r:r.update(authorized=True),lambda r:r['owner_receipt'].update(evidence_sha256='0'*64)):
            altered=copy.deepcopy(row);change(altered);raw=encoded(altered);identity=store.digest(raw)
            (root/(identity+'.json')).write_bytes(raw)
            (root/'current.json').write_bytes(encoded(dict(schema=1,record_sha256=identity)))
            self.assertTrue(effective_enforcement_mode(self.f.state)['refused'])

    def test_installed_required_or_lost_plan_cannot_be_weakened_by_stage(self):
        self.f.stage()
        self.assertTrue(effective_enforcement_mode(self.f.state,'installed')['required'])
        self.assertTrue(effective_enforcement_mode(self.f.state,require_completion=True)['required'])
        self.assertTrue(effective_enforcement_mode(self.f.state,'lost')['refused'])
        self.assertTrue(effective_enforcement_mode(self.f.state,'unavailable')['refused'])

    def test_delayed_lock_and_changed_generation_refuse_before_pointer(self):
        raw,receipt=self.f.f.approve();current=self.f.current()
        with patch.object(runtime.time,'monotonic',return_value=current.at+3):
            with self.assertRaisesRegex(ValueError,'aged'):
                store.commit(self.f.state,None,runtime.record(raw,receipt,'staged'),
                             lambda:runtime.final_guard(current,raw,receipt,'staged'))
        self.assertEqual(store.current(self.f.state),(None,None))
        with patch('health_parts.merge_probe_context.verified_landing',return_value=self.f.root/'other'):
            with self.assertRaisesRegex(ValueError,'generation'):
                runtime.install_stage(raw,receipt)
        self.assertEqual(store.current(self.f.state),(None,None))

    def test_current_owner_change_inside_final_guard_preserves_previous_bytes(self):
        raw,receipt,_=self.f.stage();before=self.f.snapshot();current=self.f.current()
        self.f.f.append('Unrelated discussion?','not permission',stamp='2026-11-15T00:01:30Z')
        with self.assertRaises(ValueError):runtime.final_guard(current,raw,receipt,'staged')
        self.assertEqual(self.f.snapshot(),before)

    def test_known_stage_replay_is_byte_idempotent_and_foreign_cas_fails(self):
        raw,receipt,identity=self.f.stage();before=self.f.snapshot()
        self.assertEqual(runtime.install_stage(raw,receipt),identity)
        self.assertEqual(self.f.snapshot(),before)
        with self.assertRaisesRegex(ValueError,'selection changed'):
            store.commit(self.f.state,'0'*64,runtime.record(raw,receipt,'staged'),lambda:self.fail('CAS before guard'))
        self.assertEqual(self.f.snapshot(),before)

    def test_prior_activation_cannot_be_downgraded_by_new_stage(self):
        raw,receipt=self.f.f.approve()
        (self.f.state/'merge-record-activated').write_text('retained history\n')
        before=self.f.snapshot()
        with self.assertRaisesRegex(ValueError,'downgraded'):runtime.install_stage(raw,receipt)
        self.assertEqual(store.current(self.f.state),(None,None))
        self.assertEqual((self.f.state/'merge-record-activated').read_bytes(),before['merge-record-activated'])

    def test_interrupted_immutable_record_publication_does_not_select_permission(self):
        raw,receipt=self.f.f.approve();atomic=store.atomic
        def fail(path,data):
            if Path(path).name=='current.json':raise OSError('fixture interruption')
            return atomic(path,data)
        with patch.object(store,'atomic',side_effect=fail),self.assertRaises(OSError):runtime.install_stage(raw,receipt)
        self.assertEqual(store.current(self.f.state),(None,None))
        self.assertTrue(effective_enforcement_mode(self.f.state)['refused'])
        self.assertTrue(list(store.directory(self.f.state).glob('*.json')))
        self.assertFalse(effective_enforcement_mode(self.f.state)['required'])
        runtime.install_stage(raw,receipt)
        self.assertFalse(effective_enforcement_mode(self.f.state)['refused'])
