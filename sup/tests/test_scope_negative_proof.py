"""Stage2 negative-review proofs use the real full isolation verifier."""
import copy
from pathlib import Path
import tempfile
import unittest
from scope_production import proof_policy,proofs,contract
from sup.tests import scope_contract_fixture as fixture
from sup.tests.scope_proof_records_fixture import record,proven


class ScopeNegativeProof(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=fixture.Provider(Path(temp.name))
        self.plan,self.row,_,self.details=record(self.p)
        verdict=dict(outcome='FAIL',findings=['missing detector'],reason='Exact reviewed scope lacks the required detector')
        ref,reply=proven(self.p,'review-codex',self.details['subject'],verdict)
        self.review=dict(self.details['reviews']['Codex'],**verdict,proof=ref,reviewer=reply['identity'])

    def verify(self,review=None):
        return proof_policy.refusal(self.plan,self.row,self.review if review is None else review,self.p,fixture.BASE)

    def test_negative_review_proves_exact_measurement_subject_and_independent_run(self):
        reply,payload,transaction=self.verify()
        self.assertEqual(reply['answer']['outcome'],'FAIL')
        self.assertEqual(payload,self.details['payload'])
        initial={k:v for k,v in self.details['measured']['envelope']['request'].items() if k!='sources'}
        self.assertEqual(transaction,contract.sha(contract.encoded(initial)))

    def test_pass_review_is_not_a_semantic_refusal(self):
        with self.assertRaisesRegex(ValueError,'not a semantic'):self.verify(self.details['reviews']['Codex'])

    def test_malformed_verdict_is_not_a_proven_dispute(self):
        for change in (dict(outcome='UNKNOWN'),dict(findings=None),dict(reason='')):
            with self.subTest(change=change),self.assertRaisesRegex(ValueError,'malformed'):
                proof_policy.negative_review(dict(self.review,**change))

    def test_altered_metadata_or_reused_discovery_proof_cannot_claim_refusal(self):
        for change in (dict(head='b'*40),dict(objective='different'),dict(proof=self.details['payload']['discovery_proof'])):
            with self.subTest(change=change),self.assertRaises(ValueError):self.verify(dict(self.review,**change))

    def test_tampered_retained_review_bytes_refuse_full_verification(self):
        manifest=proofs.manifest(self.p,self.review['proof']);member=manifest['files']['analysis-response.json']
        path=self.p.state/'plan-scope-proof-files'/member['evidence_sha256'];path.write_bytes(b'tampered')
        with self.assertRaises(ValueError):self.verify()

    def test_reviewer_cannot_reuse_the_assembly_identity(self):
        subject=copy.deepcopy(self.details['subject']);subject['proposal']['author']['instance']='same-reviewer'
        subject['proposal_sha256']=contract.sha(contract.encoded(subject['proposal']))
        verdict={k:self.review[k] for k in ('outcome','findings','reason')}
        ref,reply=proven(self.p,'review-codex',subject,verdict,instance='same-reviewer')
        review=dict(self.review,sha256=subject['proposal_sha256'],reviewer=reply['identity'],proof=ref)
        with self.assertRaisesRegex(ValueError,'independent'):self.verify(review)
