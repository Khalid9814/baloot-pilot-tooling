"""Member integrity and real verifier refusal on synthetic sealed evidence."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from isolate_parts import scope_contract as sc
from isolation_policy import digest
from isolation_audit import seal
from scope_production import proofs,storage,contract as c
from sup.tests.scope_contract_fixture import Provider,BASE
from sup.tests.scope_proof_records_fixture import sealed,proven


class ScopeProofMembers(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=Provider(Path(temp.name));self.subject=dict(base=BASE,objective='Synthetic source analysis only')

    def test_exact_request_base_agent_model_and_stage_bind_to_verified_members(self):
        ref,result=proven(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
        raw=sc.encoded(result['envelope'])
        for changes in (dict(raw=raw+b' '),dict(base='c'*40),dict(agent='Claude'),
                        dict(model='other-model'),dict(stage='measure')):
            with self.subTest(changes=changes),self.assertRaises(ValueError):proofs.consume(self.p,ref,**changes)

    def test_full_verifier_rejects_shadow_incomplete_and_tampered_receipts(self):
        for options in (dict(mode='shadow'),dict(complete=False)):
            raw,directory,_=sealed(self.p,'discover',self.subject,dict(inspect=['docs/source.md']),**options)
            with self.subTest(options=options),self.assertRaises(ValueError):proofs.capture(self.p.state,directory,raw)
        raw,directory,_=sealed(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
        (directory/'receipt.json').write_bytes(b'{}')
        with self.assertRaises((ValueError,KeyError)):proofs.capture(self.p.state,directory,raw)

    def test_resealed_wrong_purpose_is_refused(self):
        raw,directory,config=sealed(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
        config['purpose']='packet-position';(directory/'config.json').write_text(json.dumps(config))
        rows=[dict(seq=1,event='start'),dict(seq=2,event='complete',ok=True)]
        (directory/'proxy.jsonl').write_text(''.join(json.dumps(dict(row,run_id=config['run_id'],config_hash=digest(config)))+'\n' for row in rows))
        seal(directory,config,config['run_id'],'prove',0,True)
        with self.assertRaises(ValueError):proofs.capture(self.p.state,directory,raw)

    def test_absent_member_hash_mismatch_and_escape_inventory_refuse(self):
        ref,_=proven(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
        manifest=proofs.manifest(self.p,ref)
        member=manifest['files']['analysis-request.json']
        path=self.p.state/'plan-scope-proof-files'/member['evidence_sha256'];raw=path.read_bytes();path.unlink()
        with self.assertRaises(FileNotFoundError):proofs.consume(self.p,ref)
        path.write_bytes(b'wrong')
        with self.assertRaisesRegex(ValueError,'bytes/hash'):proofs.consume(self.p,ref)
        path.write_bytes(raw)
        altered=copy.deepcopy(manifest);altered['files']['../escape']=altered['files'].pop('analysis-request.json')
        with self.assertRaisesRegex(ValueError,'inventory'):
            proofs.consume(self.p,storage.retain(self.p.state,altered))

    def test_members_and_total_archive_have_independent_byte_limits(self):
        ref,_=proven(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
        with patch.object(proofs,'MEMBER_LIMIT',1),self.assertRaisesRegex(ValueError,'bytes/hash'):
            proofs.consume(self.p,ref)
        with patch.object(proofs,'TOTAL_LIMIT',1),self.assertRaisesRegex(ValueError,'total byte'):
            proofs.consume(self.p,ref)
        with patch.object(proofs,'COUNT_LIMIT',1),self.assertRaisesRegex(ValueError,'inventory'):
            proofs.consume(self.p,ref)


if __name__=='__main__':unittest.main()
