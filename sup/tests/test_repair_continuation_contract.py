"""Hosted real chained Owner authority with content/round-bound checkpoints."""
import hashlib
import json
import os
import unittest
from unittest.mock import patch
from sup.tests import owner_fixture
from sup.tests.repair_round_fixture import RoundFixture, load, transact
from owner_continuation import question, verify_grant


class Continuation(RoundFixture, unittest.TestCase):
    def grant(self, *, later=None, allowance=2):
        row=load(self.state,7);checkpoint=next(c for c in row['checkpoints'] if c['id']==row['checkpoint'])
        text=question('Khalid9814/baloot-platform',7,checkpoint['count'],allowance,row['incident_sha256'])
        block=f'- 2026-11-12T01:00:00Z OWNER chat CONTINUE-7 Question: «{text}» Answer verbatim: «yes»'
        ledger=block+'\n'
        if later is not None:
            ledger+=f'- 2026-11-12T01:01:00Z OWNER chat CONTINUE-7-LATER Question: «{text}» Answer verbatim: «{later}»\n'
        env=owner_fixture.write(self.state,ledger)
        record=dict(operation='continue',repo='Khalid9814/baloot-platform',pr=7,
                    checkpoint=checkpoint['count'],allowance=allowance,incident_sha256=row['incident_sha256'],
                    evidence_url='ledger:2026-11-12T01:00:00Z')
        (self.state/'owner-continue-7').write_text(json.dumps(record))
        return dict(env,BALOOT_OWNER_LEDGER=env['LEDGER']),hashlib.sha256(block.encode()).hexdigest()

    def test_real_chain_same_grant_survives_timestamps_and_handled_rename(self):
        self.adopt(5);self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
        env,identity=self.grant()
        with patch.dict(os.environ,env):
            row=load(self.state,7)
            self.assertEqual(verify_grant(self.state,7,5,5,row['incident_sha256']),(identity,7))
            transact(self.state,7,'continue',grant=identity)
            path=self.state/'ESCALATE-7';os.utime(path,(2000000000,2000000000))
            path.rename(self.state/'ESCALATE-7.handled-telegram-1')
            self.assertEqual(verify_grant(self.state,7,5,5,row['incident_sha256']),(identity,7))
            self.assertFalse(transact(self.state,7,'check',lease=self.lease)['stopped'])

    def test_real_superseding_denial_stops_publication_and_new_writer(self):
        self.adopt(5);self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
        env,identity=self.grant()
        with patch.dict(os.environ,env):transact(self.state,7,'continue',grant=identity)
        env,_=self.grant(later='no')
        with patch.dict(os.environ,env):
            with self.assertRaisesRegex(ValueError,'disposition'):
                transact(self.state,7,'check',lease=self.lease)
            with self.assertRaises(ValueError):self.reserve()
        self.assertTrue(load(self.state,7)['stopped'])
        self.assertEqual(self.charged(),5)

    def test_same_grant_does_not_renew_allowance_across_multiple_claims(self):
        self.adopt(5);self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
        env,identity=self.grant()
        with patch.dict(os.environ,env):
            transact(self.state,7,'continue',grant=identity)
            first=self.reserve();self.step(first);self.complete(first)
            self.claim('sknana',240)
            second=self.reserve();self.step(second);self.complete(second)
            self.claim(pid=121)
            with self.assertRaisesRegex(ValueError,'exhausted'):self.reserve()
            with self.assertRaises(ValueError):transact(self.state,7,'check',lease=self.lease)
        self.assertEqual(self.charged(),7)
        self.assertNotEqual(load(self.state,7)['incident_sha256'],json.loads((self.state/'owner-continue-7').read_text())['incident_sha256'])

    def test_new_policy_bytes_refuse_prior_grant_without_consulting_mtime(self):
        self.adopt(5);self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
        env,identity=self.grant()
        with patch.dict(os.environ,env):
            transact(self.state,7,'continue',grant=identity)
            path=self.state/'ESCALATE-7';path.write_text('7 SCOPE_UPDATE_REQUIRED outside.py\n');os.utime(path,(1,1))
            with self.assertRaisesRegex(ValueError,'new policy'):
                verify_grant(self.state,7,5,5,load(self.state,7)['incident_sha256'])
        self.assertEqual(self.charged(),5)

    def test_same_authorized_checkpoint_retry_never_reopens_or_reasks(self):
        self.adopt(5);self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
        env,identity=self.grant()
        from owner_continuation import ask_stopped
        with patch.dict(os.environ,env),patch('subprocess.run',return_value=__import__('subprocess').CompletedProcess([],0)) as delivery:
            ask_stopped(self.state,7)
            transact(self.state,7,'continue',grant=identity)
            marker=self.state/'ESCALATE-7';marker.rename(self.state/'ESCALATE-7.handled-telegram-1')
            for _ in range(3):
                result=self.rpc('checkpoint',kind='round-limit',inputs_sha256='a'*64)
                self.assertEqual(result['round_receipt']['outcome'],'same-authorized-checkpoint')
                self.assertFalse(result['stopped']);ask_stopped(self.state,7)
            delivery.assert_called_once()
            self.assertFalse(marker.exists())
            self.assertEqual(len(load(self.state,7)['checkpoints']),1)
            self.assertEqual(self.charged(),5)

    def test_actual_check_supersedes_new_policy_then_new_exact_owner_decision_resumes(self):
        self.adopt(3);self.rpc('checkpoint',kind='nochange',inputs_sha256='a'*64)
        env,old_identity=self.grant(allowance=5)
        from owner_continuation import ask_stopped
        with patch.dict(os.environ,env),patch('subprocess.run',return_value=__import__('subprocess').CompletedProcess([],0)) as delivery:
            ask_stopped(self.state,7);transact(self.state,7,'continue',grant=old_identity)
            prior=load(self.state,7);old_checkpoint=prior['checkpoints'][0]
            incident=self.state/'ESCALATE-7';raw=b'7 genuine-new-policy exact requirement\n';incident.write_bytes(raw)
            os.utime(incident,(1,1))
            with self.assertRaisesRegex(ValueError,'disposition'):transact(self.state,7,'check',lease=self.lease)
            changed=load(self.state,7)
            self.assertNotEqual(changed['checkpoint'],prior['checkpoint'])
            self.assertEqual(changed['checkpoints'][0],old_checkpoint)
            self.assertEqual(changed['checkpoints'][1]['captured']['ESCALATE-7'],raw.hex())
            self.assertEqual(incident.read_bytes(),raw)
            self.assertEqual(self.charged(),3)
            ask_stopped(self.state,7);ask_stopped(self.state,7)
            self.assertEqual(delivery.call_count,2)
        env,new_identity=self.grant(allowance=5)
        with patch.dict(os.environ,env):
            resumed=transact(self.state,7,'check',lease=self.lease)
            self.assertFalse(resumed['stopped'])
            self.assertEqual(resumed['grant'],new_identity)
            self.assertNotEqual(new_identity,old_identity)
            self.assertEqual(resumed['grant_checkpoint'],changed['checkpoint'])
            attempt=self.reserve();self.assertTrue(self.step(attempt))
            self.assertEqual(self.charged(),4)
            self.assertEqual(incident.read_bytes(),raw)
