"""Stage3 exact phase-ledger binding; full proof verification is the caller's prerequisite."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from scope_production import phases,contract


class ScopeRefusalLedger(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup);self.state=Path(temp.name)
        envelope=dict(stage='review-codex',agent='Codex',model='model',request=dict(proposal='exact-subject'))
        self.reply=dict(envelope=envelope);self.review=dict(proof=dict(evidence_url='scope-artifact:'+'a'*64,evidence_sha256='a'*64))
        self.binding=dict(stage=envelope['stage'],agent=envelope['agent'],model=envelope['model'],request_sha256=contract.sha(contract.encoded(envelope['request'])))
        self.row=dict(status='confirmed',attempt=1,generation='generation',envelope=envelope,proof=self.review['proof'])
        self.path=self.state/'plan-scope-measurements/S1'/('b'*64)/'review-codex-attempts.json';self.path.parent.mkdir(parents=True)

    def verify(self,rows=None,binding=None):
        self.path.write_text(json.dumps(dict(version=1,binding=binding or self.binding,attempts=rows or [self.row])))
        phases.confirmed_refusal(self.state,'S1','b'*64,self.reply,self.review)

    def test_exact_confirmed_ledger_is_accepted(self):self.verify()

    def test_unconfirmed_or_other_proof_envelope_or_model_refuses(self):
        for change in (dict(status='unknown'),dict(proof={}),dict(envelope={})):
            with self.subTest(change=change),self.assertRaises(ValueError):self.verify([dict(self.row,**change)])
        with self.assertRaises(ValueError):self.verify(binding=dict(self.binding,model='other'))

    def test_ledger_budget_cannot_be_rewritten_to_claim_confirmation(self):
        with self.assertRaisesRegex(ValueError,'budget'):
            self.verify([dict(self.row,attempt=n) for n in (1,2,3,4)])
        with self.assertRaisesRegex(ValueError,'budget'):self.verify([dict(self.row,attempt=2)])

    def test_nonregular_ledger_refuses_before_reader(self):
        self.verify();self.path.unlink();self.path.symlink_to(self.state/'outside')
        with self.assertRaises(OSError):phases.confirmed_refusal(self.state,'S1','b'*64,self.reply,self.review)

    def test_ledger_identity_cannot_escape_its_canonical_transaction(self):
        self.verify()
        for sid,transaction in (('../S1','b'*64),('S1','../escape')):
            with self.subTest(sid=sid,transaction=transaction),self.assertRaisesRegex(ValueError,'identity'):
                phases.confirmed_refusal(self.state,sid,transaction,self.reply,self.review)
