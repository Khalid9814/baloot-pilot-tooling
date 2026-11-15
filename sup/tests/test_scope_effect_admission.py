"""Hosted real reservation and governor gates; no scope CLI or model effect."""
from scope_production.source_context import canonical,digest
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from scope_production import admission
from scope_production.phases import Deferred


class ScopeEffectAdmission(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.state=Path(temp.name);self.sid='S1'
        host=patch.dict(os.environ,BALOOT_HOST='khalidWorks');host.start();self.addCleanup(host.stop)


    def observer(self):
        stream=(self.state/'plan-remedy.lock').open('a');self.addCleanup(stream.close)
        return stream


    def test_direct_lease_reserves_and_retains_inherited_open_description(self):
        with admission.lease(self.state,self.sid) as descriptor:
            with admission.lease(self.state,self.sid,descriptor):pass
            probe=self.observer()
            with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
        fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)


    def test_same_inode_is_not_enough_competing_open_description_refuses(self):
        owner=self.observer();contender=self.observer()
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with self.assertRaises(Deferred):
            with admission.lease(self.state,self.sid,contender.fileno()):self.fail('competing lease admitted')
        with self.assertRaises(Deferred):
            with admission.lease(self.state,self.sid):self.fail('busy direct lease admitted')


    def test_unlocked_inherited_description_is_actually_locked(self):
        inherited=self.observer();probe=self.observer()
        with admission.lease(self.state,self.sid,inherited.fileno()):
            with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Do not release the parent's OFD on child-context exit.
        with self.assertRaises(BlockingIOError):fcntl.flock(probe,fcntl.LOCK_EX|fcntl.LOCK_NB)


    def test_wrong_host_and_wrong_lock_fail_before_body(self):
        with patch.dict(os.environ,BALOOT_HOST='fixture-other'),self.assertRaisesRegex(ValueError,'authoritative'):
            with admission.lease(self.state,self.sid):self.fail('wrong host admitted')
        self.observer()
        with (self.state/'other').open('a') as wrong,self.assertRaisesRegex(ValueError,'differs'):
            with admission.lease(self.state,self.sid,wrong.fileno()):self.fail('wrong inode admitted')


    def observation(self,level,updated=1000):
        slots,workers={'green':(5,4),'red':(2,2),'yellow':(3,3)}[level]
        (self.state/'load-level').write_text(f'LEVEL={level}\nSLOTS={slots}\nVITEST_WORKERS={workers}\nUPDATED={updated}\nSINCE=1\nGENERATION='+('a'*32)+'\nREASON=fixture\n')


    def test_real_policy_green_admits_red_and_stale_do_not_start_work(self):
        with patch('time.time',return_value=1000):
            self.observation('green');admission.capacity(self.state,self.state,self.sid)
            self.observation('red')
            with self.assertRaises(Deferred):admission.capacity(self.state,self.state,self.sid)
            self.observation('green',updated=1)
            with self.assertRaises(Deferred):admission.capacity(self.state,self.state,self.sid)


    def test_fresh_guard_rechecks_green_to_red_race(self):
        from plan_remedy import load_allowed
        def change_after_admission(state,remedy,sid):
            admitted=load_allowed(state,remedy,sid);self.assertTrue(admitted)
            self.observation('red');return admitted
        with patch('time.time',return_value=1000):
            self.observation('green')
            with self.assertRaisesRegex(Deferred,'fresh governor'):
                admission.capacity(self.state,self.state,self.sid,change_after_admission)


    def test_live_model_adapter_without_owned_lease_refuses_before_boundary(self):
        from scope_production.adapters import Models
        from sup.tests.scope_transaction_fixture import TransactionFixture
        from scope_production.contract import open_entries
        f=TransactionFixture();f.setUp();self.addCleanup(f.doCleanups)
        models=Models(state=f.root,provider=f.p)
        subject=dict(slice_id=f.row['slice_id'],base='a'*40,objective=f.row['objective'],
            source_sha256=f.plan['_source_sha256'],source_context=canonical(f.plan,f.row),
            source_context_sha256=digest(f.plan,f.row),original_expected_files=f.row['expected_files'],
            open_entries=open_entries(f.row),owner_scope=None,primary_sources={})
        with patch('isolate_parts.scope_runner.invoke') as invoke,self.assertRaisesRegex(ValueError,'owned remedy reservation'):
            models.prepare('Codex','discover',subject)
        invoke.assert_not_called()


    def test_live_prepare_rechecks_fresh_capacity_with_owned_lease_before_each_phase(self):
        from scope_production.adapters import Models
        from sup.tests.scope_transaction_fixture import TransactionFixture
        from scope_production.contract import open_entries
        f=TransactionFixture();f.setUp();self.addCleanup(f.doCleanups)
        self.state=f.root;self.sid=f.row['slice_id']
        subject=dict(slice_id=self.sid,base='a'*40,objective=f.row['objective'],source_sha256=f.plan['_source_sha256'],
            source_context=canonical(f.plan,f.row),source_context_sha256=digest(f.plan,f.row),
            original_expected_files=f.row['expected_files'],open_entries=open_entries(f.row),owner_scope=None,primary_sources={})
        with admission.lease(self.state,self.sid) as descriptor,patch('time.time',return_value=1000), \
             patch('isolate_parts.scope_runner.invoke') as boundary:
            models=Models(state=self.state,provider=f.p,reservation_fd=descriptor,admission_root=self.state)
            self.observation('green')
            raw=models.prepare('Codex','discover',subject)
            self.assertEqual(json.loads(raw)['stage'],'discover')
            self.observation('red')
            with self.assertRaises(Deferred):models.prepare('Codex','measure',subject)
            boundary.assert_not_called()

    def test_live_prepare_cannot_replace_current_owner_constraint_with_claimed_metadata(self):
        from scope_production.adapters import Models
        from sup.tests.scope_transaction_fixture import TransactionFixture
        from scope_production.contract import open_entries
        f=TransactionFixture();f.setUp();self.addCleanup(f.doCleanups)
        self.state=f.root;self.sid=f.row['slice_id']
        subject=dict(slice_id=self.sid,base='a'*40,objective=f.row['objective'],source_sha256=f.plan['_source_sha256'],
            source_context=canonical(f.plan,f.row),source_context_sha256=digest(f.plan,f.row),
            original_expected_files=f.row['expected_files'],open_entries=open_entries(f.row),owner_scope=None,primary_sources={})
        subject['owner_scope']={'claimed':'yes'}
        with admission.lease(self.state,self.sid) as descriptor,patch('isolate_parts.scope_runner.invoke') as boundary:
            models=Models(state=self.state,provider=f.p,reservation_fd=descriptor,admission_root=self.state)
            with self.assertRaisesRegex(ValueError,'PLAN-SCOPE changed'):models.prepare('Codex','discover',subject)
            boundary.assert_not_called()
