"""Full record checks over synthetic sealed proofs, never physical qualification."""
import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from scope_production import contract as c,proofs,storage
from sup.tests.scope_contract_fixture import Provider,BASE
from sup.tests.scope_proof_records_fixture import record,proven,sealed


class FullScopeRecords(unittest.TestCase):
    def setUp(self):
        from sup.tests.scope_git_test_support import install
        install(self)
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=Provider(Path(temp.name))

    def test_full_record_binds_all_four_proofs_without_installing_scope(self):
        plan,row,value,data=record(self.p)
        payload,metadata=c.validate_record(plan,row,value,self.p)
        self.assertEqual(payload,data['payload'])
        self.assertEqual(metadata['base'],BASE)
        self.assertEqual(metadata['evidence_sha256'],value['proposal']['evidence_sha256'])
        self.assertEqual(len(metadata['isolation_proofs']),4)
        checked=[proofs.consume(self.p,reference) for reference in metadata['isolation_proofs']]
        self.assertEqual(len({r['identity']['instance'] for r in checked}),4)
        self.assertEqual(len({r['isolation']['run_id'] for r in checked}),4)
        self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_missing_or_semantically_failed_review_cannot_install_or_validate(self):
        plan,row,value,data=record(self.p)
        with self.assertRaisesRegex(ValueError,'two independent'):
            c.validate_record(plan,row,dict(value,reviews=value['reviews'][:1]),self.p)
        bad=copy.deepcopy(data['reviews']['Codex']);bad.update(outcome='FAIL',findings=['unresolved source gap'])
        replacement=storage.retain(self.p.state,bad)
        with self.assertRaisesRegex(ValueError,'two independent'):
            c.validate_record(plan,row,dict(value,reviews=[replacement,value['reviews'][1]]),self.p)
        self.assertFalse((self.p.state/'plan-scopes').exists())

    def test_forged_pass_cannot_override_proven_semantic_fail(self):
        plan,row,value,data=record(self.p)
        ref,reply=proven(self.p,'review-codex',data['subject'],dict(outcome='FAIL',findings=['scope gap'],reason='Required path absent'))
        forged=copy.deepcopy(data['reviews']['Codex']);forged.update(proof=ref,reviewer=reply['identity'])
        changed=dict(value,reviews=[storage.retain(self.p.state,forged),value['reviews'][1]])
        with self.assertRaisesRegex(ValueError,'proven exact proposal verdict'):
            c.validate_record(plan,row,changed,self.p)

    def test_same_review_proof_does_not_attest_a_different_source_subject(self):
        plan,row,value,data=record(self.p)
        subject=copy.deepcopy(data['subject']);subject['sources']['docs/source.md']['text']='changed review context'
        ref,reply=proven(self.p,'review-codex',subject,dict(outcome='PASS',findings=[],reason='Different context'))
        altered=copy.deepcopy(data['reviews']['Codex']);altered.update(proof=ref,reviewer=reply['identity'],reason='Different context')
        changed=dict(value,reviews=[storage.retain(self.p.state,altered),value['reviews'][1]])
        with self.assertRaisesRegex(ValueError,'proven exact proposal verdict'):
            c.validate_record(plan,row,changed,self.p)

    def test_missing_measurement_proof_and_source_drift_refuse(self):
        plan,row,value,data=record(self.p)
        payload=copy.deepcopy(data['payload']);payload.pop('measurement_proof')
        with self.assertRaises(KeyError):
            c.validate_record(plan,row,dict(value,proposal=storage.retain(self.p.state,payload)),self.p)
        self.p.files['docs/source.md']=b'Different base source bytes\n'
        with self.assertRaises(ValueError):c.validate_record(plan,row,value,self.p)

    def test_replay_uses_only_captured_bytes_after_original_proof_files_removed(self):
        plan,row,value,_=record(self.p)
        expected=c.validate_record(plan,row,value,self.p)
        saved=dict(self.p.inputs)
        for directory in ('plan-scope-artifacts','plan-scope-proof-files','synthetic-proof','synthetic-work'):
            import shutil
            shutil.rmtree(self.p.state/directory)
        def git(*args):return SimpleNamespace(**json.loads(saved['git:'+json.dumps(args)]))
        replay=SimpleNamespace(state=self.p.state,inputs={},owner=None,
            file=lambda path:saved[str(path)],git=git,read=lambda url:saved[url])
        # The verifier legitimately writes/reads its private rehydration copy;
        # the fake provider refuses every file absent from the captured mapping.
        self.assertEqual(c.validate_record(plan,row,value,replay),expected)
        reference=expected[1]['isolation_proofs'][0]
        manifest=proofs.manifest(replay,reference)
        member=manifest['files']['analysis-request.json']['evidence_sha256']
        saved[str(self.p.state/'plan-scope-proof-files'/member)]=b'corrupt captured request'
        with self.assertRaisesRegex(ValueError,'member bytes/hash'):
            c.validate_record(plan,row,value,replay)


if __name__=='__main__':unittest.main()
