"""Hosted regressions: real repository citations must reach measurement/review.

Sealed syscall fixtures use the full verifier, never live model calls or a
mocked isolation verdict. Repository existence alone is insufficient context.
"""
from pathlib import Path
import tempfile
import unittest
from scope_production import contract,proof_policy
from sup.tests.scope_contract_fixture import Provider,BASE
from sup.tests.scope_proof_records_fixture import record,proven


class ScopeProofCitationContext(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.p=Provider(Path(temporary.name))

    def test_empty_discovery_and_measurement_sources_cannot_prove_repository_citation(self):
        plan,row,value,data=record(self.p,documents={})
        # The payload's quote/hash really matches the pinned repository. Only
        # proof that the model and reviewers received that document is missing.
        contract.verify_payload(plan,row,data['payload'],self.p)
        with self.assertRaisesRegex(ValueError,'citation absent from proven measurement sources'):
            contract.validate_record(plan,row,value,self.p)
        self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_nonempty_unrelated_documents_do_not_prove_the_cited_file_was_supplied(self):
        path='docs/architecture/VERIFIER_CONSOLIDATION.md';raw=self.p.files[path]
        documents={path:dict(sha256=contract.sha(raw),text=raw.decode())}
        plan,row,value,data=record(self.p,documents=documents)
        self.assertEqual(data['subject']['sources'],documents)
        with self.assertRaisesRegex(ValueError,'citation absent from proven measurement sources'):
            contract.validate_record(plan,row,value,self.p)

    def test_negative_review_cannot_make_unsupplied_citation_a_permanent_refusal(self):
        plan,row,_,data=record(self.p,documents={})
        answer=dict(outcome='FAIL',findings=['Unresolved scope'],reason='Scope omits a required detector')
        ref,reply=proven(self.p,'review-codex',data['subject'],answer)
        review=dict(data['reviews']['Codex'],**answer,proof=ref,reviewer=reply['identity'])
        with self.assertRaisesRegex(ValueError,'citation absent from proven measurement sources'):
            proof_policy.refusal(plan,row,review,self.p,BASE)

    def test_exact_supplied_document_binds_measurement_and_both_review_contexts(self):
        plan,row,value,data=record(self.p)
        payload,metadata=contract.validate_record(plan,row,value,self.p)
        self.assertEqual(payload,data['payload'])
        self.assertEqual(len(metadata['isolation_proofs']),4)
        self.assertEqual(data['subject']['sources'],data['measured']['envelope']['request']['sources'])
        self.assertIn(payload['coverage'][0]['citations'][0]['path'],data['subject']['sources'])


if __name__=='__main__':unittest.main()
