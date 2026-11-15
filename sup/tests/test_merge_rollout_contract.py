"""Hosted regressions for dormant exact-byte current Owner assent, not activation."""
import copy
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from sup.tests import merge_rollout_fixture as fixtures
from health_parts import merge_rollout_contract as contract
from owner_channel import callback_answers, text_answer


class RolloutContract(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.f=fixtures.Fixture(tmp.name)

    def test_current_chained_exact_question_is_assent_only_and_read_only(self):
        raw,receipt=self.f.approve()
        before={str(p):p.read_bytes() for p in self.f.root.rglob('*') if p.is_file()}
        result=self.f.verify(raw,receipt)
        self.assertEqual(result.proposal_sha256,contract.digest(raw))
        self.assertEqual(result.checkpoint,self.f.owner.checkpoint())
        self.assertEqual(result.evidence_url,receipt['evidence_url'])
        self.assertEqual(before,{str(p):p.read_bytes() for p in self.f.root.rglob('*') if p.is_file()})
        self.assertFalse((self.f.state/'enforce-merge-record').exists())
        self.assertFalse((self.f.state/'merge-record-activated').exists())
        with self.assertRaises(FrozenInstanceError):result.checkpoint='0'*64

    def test_every_binding_is_visible_and_current_drift_refuses(self):
        raw,receipt=self.f.approve();question=contract.question(raw)
        self.assertIn(raw.decode(),question)
        self.assertEqual(callback_answers(question),{'a':'اعتمد','r':'لا'})
        with self.assertRaises(ValueError):text_answer(contract.SUBJECT,question,'اعتمد')
        replacements=dict(repo='other/repo',pr=8,head='2'*40,product_base='2'*40,trusted_base='2'*40,
            tooling_commit='2'*40,generation='2'*64,host='other-host',
            boot_id='22345678-1234-1234-1234-123456789abc',state_identity='2'*64)
        for key,value in replacements.items():
            with self.subTest(key=key):
                changed=dict(self.f.binding,**{key:value})
                with self.assertRaises(ValueError):self.f.verify(raw,receipt,current_binding=changed)

    def test_generic_question_hash_in_answer_or_refusal_does_not_authorize(self):
        raw=contract.encoded(self.f.value)
        for index,(question,answer) in enumerate([
                ('MERGE-ENFORCEMENT approve?','اعتمد'),
                ('Unrelated action?',contract.digest(raw)),
                (contract.question(raw),'لا'),(contract.question(raw),'اعتمد؟')]):
            with self.subTest(index=index):
                receipt=self.f.append(question,answer,stamp=f'2026-11-15T00:01:0{index}Z')
                with self.assertRaises(ValueError):self.f.verify(raw,receipt)

    def test_same_owner_instance_cannot_reuse_assent_after_current_revocation(self):
        raw,receipt=self.f.approve();self.f.verify(raw,receipt)
        self.f.append('Revoke MERGE-ENFORCEMENT now?','لا',stamp='2026-11-15T00:01:30Z')
        with self.assertRaisesRegex(ValueError,'superseded'):self.f.verify(raw,receipt)
        fresh=self.f.append(contract.question(raw),stamp='2026-11-15T00:01:40Z')
        self.assertEqual(self.f.verify(raw,fresh).evidence_url,fresh['evidence_url'])
        with self.assertRaises(ValueError):self.f.verify(raw,receipt)

    def test_malformed_later_applicable_answer_also_supersedes(self):
        raw,receipt=self.f.approve()
        self.f.append('MERGE-ENFORCEMENT unclear replacement?','maybe',stamp='2026-11-15T00:01:30Z')
        with self.assertRaisesRegex(ValueError,'superseded'):self.f.verify(raw,receipt)

    def test_uncheckpointed_append_or_checkpoint_change_during_validation_refuses(self):
        raw,receipt=self.f.approve(echo=False)
        with self.assertRaises(ValueError):self.f.verify(raw,receipt)
        self.f.echo();self.f.verify(raw,receipt)
        checkpoint=self.f.owner.checkpoint()
        with patch.object(self.f.owner,'checkpoint',side_effect=[checkpoint,checkpoint,checkpoint,'0'*64]):
            with self.assertRaises(ValueError):self.f.verify(raw,receipt)

    def test_expiry_rollback_future_approval_and_nonfinite_clock_refuse(self):
        raw,receipt=self.f.approve()
        for now in (contract.timestamp(self.f.value['issued_at'])-1,
                    contract.timestamp(self.f.value['issued_at'])+1,
                    contract.timestamp(self.f.value['expires_at']),float('nan'),float('inf'),True):
            with self.subTest(now=now):
                with self.assertRaises(ValueError):self.f.verify(raw,receipt,now=now)
        self.assertIsInstance(self.f.verify(raw,receipt),contract.OwnerAssent)

    def test_checkpoint_anchor_cannot_be_missing_or_postdate_assent(self):
        for anchor in ('0'*64,self.f.owner.checkpoint()):
            value=copy.deepcopy(self.f.value);value['owner_anchor']=anchor
            raw,receipt=self.f.approve(value)
            if anchor=='0'*64:
                with self.assertRaisesRegex(ValueError,'anchor'):self.f.verify(raw,receipt)
            else:self.f.verify(raw,receipt)
        # Reusing an approval as the next proposal anchor still requires a new
        # exact-byte assent after it; the old receipt cannot authorize new bytes.
        changed=json.loads(raw);changed['owner_anchor']=self.f.owner.checkpoint()
        with self.assertRaises(ValueError):self.f.verify(contract.encoded(changed),receipt)

    def test_marker_boolean_github_ref_and_wrong_block_digest_are_not_receipts(self):
        raw,receipt=self.f.approve()
        (self.f.state/'enforce-merge-record').write_text('staged')
        for bad in (None,True,{},dict(approved=True),dict(receipt,evidence_sha256='0'*64),
                    dict(receipt,evidence_url='https://github.com/x/y/issues/1#issuecomment-2'),
                    dict(receipt,evidence_url=receipt['evidence_url'].split('#')[0])):
            with self.subTest(receipt=bad):
                with self.assertRaises(ValueError):self.f.verify(raw,bad)

    def test_telegram_only_mode_cannot_use_bare_chained_chat_as_authority(self):
        raw,receipt=self.f.approve()
        (self.f.state/'owner-approval-mode').write_text('telegram-only\n')
        rows=fixtures.CHAIN.decode(self.f.chain.read_text())
        (self.f.state/'owner-approval-cutover.json').write_text(json.dumps({'rows':14,'head':rows[13][3]}))
        with self.assertRaisesRegex(ValueError,'TELEGRAM channel'):self.f.verify(raw,receipt)

    def test_actual_telegram_callback_receipt_is_checked_not_assumed(self):
        raw,receipt=self.f.approve_telegram()
        self.assertEqual(self.f.verify(raw,receipt).evidence_url,receipt['evidence_url'])
        path=self.f.state/'owner-telegram/100.json';original=path.read_bytes()
        changed=json.loads(original);changed['callback_query']['message']['text']='Approve unrelated action?'
        path.write_bytes(contract.encoded(changed))
        with self.assertRaises(ValueError):self.f.verify(raw,receipt)
        path.write_bytes(original)
        self.assertEqual(self.f.verify(raw,receipt).proposal_sha256,contract.digest(raw))

    def test_activation_assent_binds_digest_but_cannot_claim_executable_success(self):
        value=copy.deepcopy(self.f.value);value.update(purpose='activate',probe_sha256='3'*64)
        raw,receipt=self.f.approve(value)
        result=self.f.verify(raw,receipt,purpose='activate')
        self.assertEqual(result.proposal_sha256,contract.digest(raw))
        self.assertEqual(result.purpose,'activate')
        with self.assertRaisesRegex(ValueError,'purpose'):self.f.verify(raw,receipt)
        self.assertFalse(hasattr(result,'probe_passed'));self.assertFalse(hasattr(result,'activated'))
        changed=json.loads(raw);changed['probe_sha256']='4'*64
        with self.assertRaises(ValueError):self.f.verify(contract.encoded(changed),receipt,purpose='activate')
        self.assertEqual(list(self.f.state.iterdir()),[])

    def test_schema_duplicate_fields_and_unbounded_or_wrong_purpose_refuse(self):
        raw=contract.encoded(self.f.value)
        with self.assertRaises(ValueError):contract.read_proposal(raw+b'\n')
        with self.assertRaises(ValueError):contract.read_proposal(raw.replace(b'"schema":1',b'"schema":1,"schema":1'))
        for fields in ({'schema':True},{'purpose':'enforce'},{'approved':True},{'probe_sha256':'3'*64},
                       {'expires_at':'2026-11-16T00:00:01Z'},{'expires_at':self.f.value['issued_at']},
                       {'issued_at':'2026-11-15T00:00:00+00:00'},{'purpose':'activate'}):
            with self.subTest(fields=fields):
                with self.assertRaises(ValueError):contract.proposal(dict(self.f.value,**fields))
        binding=dict(self.f.binding,trusted_base=self.f.binding['tooling_commit'])
        with self.assertRaises(ValueError):contract.proposal(dict(self.f.value,binding=binding))


if __name__=='__main__':unittest.main()
