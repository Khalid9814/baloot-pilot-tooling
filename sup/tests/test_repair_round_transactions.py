"""Hosted regressions for the central repair lease/attempt/credit contract."""
import copy
import json
import unittest
from unittest.mock import patch
from sup.tests.repair_round_fixture import RoundFixture, load, rounds, save, transact
from repair_lifecycle.records import legacy_inventory, lease_identity, REPAIR_PROTOCOL


class Transactions(RoundFixture, unittest.TestCase):
    def test_absent_and_zero_counters_are_not_initial_allowance_authority(self):
        for raw in (None, '0\n'):
            with self.subTest(raw=raw):
                if raw is not None: (self.state/'fixcount-7').write_text(raw)
                with self.assertRaisesRegex(ValueError, 'adoption required'): self.reserve()
                self.assertFalse((self.state/'pr-lifecycle-7.json').exists())

    def test_adoption_cannot_discard_observed_legacy_count(self):
        (self.state/'fixcount-7').write_text('7\n')
        row = load(self.state,7)
        request=dict(inventory=legacy_inventory(self.state,7),baseline=6,reason='test',token='a'*32)
        with self.assertRaisesRegex(ValueError,'discard'):
            rounds.adopt(self.state,7,row,request,self.lease)
        self.assertNotIn('rounds',row)

    def test_adoption_inventory_is_a_cas_not_a_replica_authority(self):
        row=load(self.state,7)
        request=dict(inventory=legacy_inventory(self.state,7),baseline=5,reason='test',token='a'*32)
        (self.state/'fixcount-7').write_text('1\n')
        with self.assertRaisesRegex(ValueError,'changed'):
            rounds.adopt(self.state,7,row,request,self.lease)
        self.assertNotIn('rounds',row)

    def test_substeps_charge_one_round_and_duplicate_step_never_grants_launch(self):
        self.adopt(2); attempt=self.reserve()
        self.assertTrue(self.step(attempt))
        self.assertFalse(self.step(attempt))
        self.assertTrue(self.step(attempt,2))
        self.assertEqual(self.reserve(),attempt)
        self.assertEqual(self.charged(),3)
        self.assertEqual(len(load(self.state,7)['rounds']['attempts'][0]['steps']),2)

    def test_substep_changed_bytes_and_sequence_gap_refuse(self):
        self.adopt(); attempt=self.reserve(); self.step(attempt)
        for ordinal,prompt in ((1,'c'*64),(3,'b'*64)):
            with self.subTest(ordinal=ordinal), self.assertRaises(ValueError):
                self.rpc('round-step',attempt=attempt,ordinal=ordinal,head='a'*40,prompt_sha256=prompt,flow='prep-fix',guidance_sha256='-')
        self.assertEqual(self.charged(),1)

    def test_admission_and_review_cannot_be_counted_writer_substeps(self):
        self.adopt(); attempt=self.reserve()
        for flow in ('prep-library','prep-review'):
            with self.subTest(flow=flow,guidance_sha256='-'), self.assertRaisesRegex(ValueError,'substep'):
                self.rpc('round-step',attempt=attempt,ordinal=1,head='a'*40,prompt_sha256='b'*64,flow=flow,guidance_sha256='-')
        self.assertEqual(load(self.state,7)['rounds']['attempts'][0]['steps'],[])

    def test_missing_lease_never_inherits_legacy_optional_lease_permission(self):
        self.adopt()
        with self.assertRaisesRegex(ValueError,'lease'):
            transact(self.state,7,'round-reserve',signature=json.dumps(dict(head='a'*40,inputs_sha256='b'*64,guidance_sha256='-')).encode().hex())
        self.assertEqual(self.charged(),0)

    def test_two_hosts_observe_same_ceiling_despite_delayed_projection(self):
        self.adopt(3); first=self.reserve(); self.complete(first)
        self.claim('sknana',240); (self.state/'fixcount-7').write_text('0\n')
        second=self.reserve(); self.complete(second)
        self.claim('khalidWorks',121); (self.state/'fixcount-7').write_text('1\n')
        with self.assertRaisesRegex(ValueError,'exhausted'): self.reserve()
        self.assertEqual(self.charged(),5)
        self.assertTrue(load(self.state,7)["stopped"])
        self.assertIn("split-checkpoint",(self.state/"ESCALATE-7").read_text())
        self.assertNotEqual(first,second)

    def test_interrupted_and_missing_completion_remain_charged_across_claims(self):
        self.adopt(2); first=self.reserve(); self.step(first)
        self.claim('sknana',240); second=self.reserve(); self.complete(second,'interrupted')
        self.assertEqual(self.charged(),4)
        attempts=load(self.state,7)['rounds']['attempts']
        self.assertIsNone(attempts[0]['completion'])
        self.assertEqual(attempts[1]['completion']['status'],'interrupted')

    def test_late_old_lease_completion_cannot_mutate_replacement_claim(self):
        self.adopt(); attempt=self.reserve(); old=dict(self.lease)
        self.claim('sknana',240); before=(self.state/'pr-lifecycle-7.json').read_bytes()
        self.lease=old
        with self.assertRaisesRegex(ValueError,'stale'): self.complete(attempt)
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)

    def test_process_identity_change_with_same_pid_and_generation_refuses(self):
        self.adopt(); attempt=self.reserve()
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        receipt=copy.deepcopy(load(self.state,7)['rounds']['attempts'][0])
        path=self.state/'claimlock-7/identity.json'; row=json.loads(path.read_text());row['created']+=1;path.write_text(json.dumps(row))
        with self.assertRaisesRegex(ValueError,'protocol upgrade required'): self.complete(attempt)
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual(self.charged(),1)
        self.assertEqual(load(self.state,7)['rounds']['attempts'][0],receipt)
        # Explicit fixture renegotiation reaches the distinct stored-attempt
        # ownership guard; it does not rewrite the attempt's original lease.
        (self.state/'claimlock-7/repair-protocol.json').write_text(json.dumps(
            dict(protocol=REPAIR_PROTOCOL,lease=lease_identity(self.state,7,self.lease))))
        with self.assertRaisesRegex(ValueError,'another process'): self.complete(attempt)
        self.assertEqual(self.charged(),1)
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertEqual(load(self.state,7)['rounds']['attempts'][0],receipt)

    def test_completed_attempt_cannot_be_reopened_by_reserve(self):
        self.adopt(); attempt=self.reserve(); self.complete(attempt)
        self.complete(attempt)
        with self.assertRaisesRegex(ValueError,'cannot start again'): self.reserve()
        self.assertEqual(self.charged(),1)

    def test_completion_records_after_stop_without_releasing_checkpoint(self):
        self.adopt(); attempt=self.reserve()
        self.rpc('checkpoint',kind='policy',inputs_sha256='e'*64)
        self.complete(attempt)
        row=load(self.state,7)
        self.assertTrue(row['stopped'])
        self.assertEqual(row['rounds']['attempts'][0]['completion']['status'],'completed')

    def test_credit_replay_is_exactly_once_and_preserves_incident(self):
        self.adopt(2); attempt=self.reserve(); self.complete(attempt); self.claim(pid=121)
        row,request=self.credit([attempt]); saved=copy.deepcopy(row)
        replay=rounds.credit(self.state,7,row,request,self.lease)
        self.assertEqual(replay,saved)
        self.assertEqual(self.charged(),2)
        with self.assertRaisesRegex(ValueError,'already credited'):
            rounds.credit(self.state,7,row,dict(request,proof_sha256='d'*64),self.lease)

    def test_worker_cannot_credit_its_own_attempt(self):
        self.adopt(); attempt=self.reserve(); self.complete(attempt)
        with self.assertRaisesRegex(ValueError,'own repair'): self.credit([attempt])
        self.assertEqual(self.charged(),1)

    def test_unknown_or_interrupted_attempt_not_freed_by_reason_or_proof_hash(self):
        self.adopt(); unknown=self.reserve(); self.claim(pid=121)
        interrupted=self.reserve(); self.complete(interrupted,'interrupted');self.claim(pid=122)
        for attempt in (unknown,interrupted):
            with self.subTest(attempt=attempt),self.assertRaisesRegex(ValueError,'unresolved'):
                self.credit([attempt])
        self.assertEqual(self.charged(),2)

    def test_owner_consumption_intent_blocks_accounting_mutation(self):
        self.adopt();before=(self.state/'pr-lifecycle-7.json').read_bytes()
        (self.state/'.owner-consume-7.json').write_text(json.dumps(dict(identity='a'*64)))
        with self.assertRaisesRegex(ValueError,'consumption pending'):self.reserve()
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)

    def test_projection_failure_does_not_lose_or_duplicate_durable_reservation(self):
        self.adopt()
        real=save
        def failure(path,*args,**kwargs):
            if path.name=='fixcount-7':raise OSError('projection interrupted')
            return real(path,*args,**kwargs)
        with patch('pr_lifecycle.save',side_effect=failure),self.assertRaises(OSError):self.reserve()
        self.assertEqual(self.charged(),1)
        identity=self.reserve()
        self.assertEqual(self.charged(),1)
        self.assertEqual(load(self.state,7)['rounds']['attempts'][0]['id'],identity)
        self.assertEqual((self.state/'fixcount-7').read_text(),'1\n')

    def test_maintenance_lease_cannot_launch_or_publish(self):
        self.adopt(); (self.state/'claimlock-7/purpose').write_text('credit-rounds\n')
        with self.assertRaisesRegex(ValueError,'maintenance'):self.reserve()
        with self.assertRaisesRegex(ValueError,'maintenance'):
            transact(self.state,7,'check',lease=self.lease)
        self.assertEqual(self.charged(),0)

    def test_dangling_owner_consumption_intent_blocks_reviewed_maintenance_before_any_write(self):
        import hashlib,os,subprocess
        from repair_lifecycle.maintenance import perform
        self.adopt()
        self.claim(pid=os.getpid())
        import decision_inventory
        decision_inventory.publish_current(self.state)
        from pathlib import Path
        import os
        import psutil
        identity = dict(pid=os.getpid(), boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                        created=psutil.Process(os.getpid()).create_time())
        (self.state/'claimlock-7/identity.json').write_text(json.dumps(identity))
        lease_identity_row = lease_identity(self.state, 7, self.lease)
        protocol = dict(protocol=REPAIR_PROTOCOL, lease=lease_identity_row)
        (self.state/'claimlock-7/repair-protocol.json').write_text(json.dumps(protocol))
        (self.state/'claimlock-7/purpose').write_text('credit-rounds\n')
        (self.state/'.owner-consume-7.json').symlink_to(self.state/'missing-intent')
        record=dict(schema='repair-maintenance/v1',operation='credit',repo='Khalid9814/baloot-platform',
                    pr=7,reason='reviewed synthetic environment fix',sources={'receipt':'a'*64},attempts=[],checkpoint='')
        proof=self.state/'reviewed-proof.json';proof.write_text(json.dumps(record))
        (self.state/'.claimlock.mutex').touch()
        before = {
            path.name: path.read_bytes()
            for path in self.state.iterdir()
            if path.is_file() and not path.is_symlink()
            and not path.name.startswith('.claim-lease')
        }
        claim_result=subprocess.CompletedProcess([],0,self.lease['generation']+'\n','')
        with patch.dict(os.environ,{'BALOOT_HOST':'khalidWorks'}),patch('repair_lifecycle.maintenance.subprocess.run',return_value=claim_result):
            with self.assertRaisesRegex(ValueError,'consumption pending'):
                perform(self.state,7,'credit',proof,hashlib.sha256(proof.read_bytes()).hexdigest())
        after = {
            path.name: path.read_bytes()
            for path in self.state.iterdir()
            if path.is_file() and not path.is_symlink()
            and not path.name.startswith('.claim-lease')
        }
        self.assertEqual(after, before)
        self.assertTrue((self.state/'.owner-consume-7.json').is_symlink())
        self.assertNotIn('maintenance_proofs',load(self.state,7))
