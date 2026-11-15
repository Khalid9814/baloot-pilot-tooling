"""Hosted capture and content-addressed read regressions; synthetic full proofs."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from plan_audit import Replay
from plan_evidence import Provider as EvidenceProvider
from scope_production import proofs, storage, contract
from sup.tests import scope_contract_fixture as fixture
from sup.tests.scope_proof_records_fixture import sealed


class ScopeProofCaptureSafety(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.p=fixture.Provider(Path(temp.name))
        self.subject=dict(base=fixture.BASE,objective='Synthetic source analysis only')

    def test_capture_retains_verified_private_bytes_after_original_members_replaced(self):
        for kind in ('fifo','symlink'):
            with self.subTest(kind=kind):
                raw,directory,_=sealed(self.p,'discover',self.subject,dict(inspect=['docs/source.md']))
                originals={p.name:p.read_bytes() for p in directory.iterdir()}
                verify=proofs.verify_reply;calls=[]
                def verified(answer,evidence,*args,**kwargs):
                    reply=verify(answer,evidence,*args,**kwargs)
                    self.assertNotEqual(Path(evidence),directory);calls.append(Path(evidence))
                    for name in originals:
                        member=directory/name;member.unlink()
                        if kind=='fifo':os.mkfifo(member)
                        else:member.symlink_to(directory/'not-authoritative')
                    return reply
                with patch.object(proofs,'verify_reply',side_effect=verified):
                    ref=proofs.capture(self.p.state,directory,raw)
                self.assertEqual(len(calls),1);self.assertFalse(calls[0].exists())
                archive=proofs.manifest(self.p,ref)
                self.assertEqual(set(archive['files']),set(originals))
                for name,member in archive['files'].items():
                    self.assertEqual(proofs.read_member(self.p,member),originals[name])
                reply=proofs.consume(self.p,ref,raw=raw,stage='discover')
                self.assertEqual(reply['answer'],dict(inspect=['docs/source.md']))

    def live_reader(self):
        p=SimpleNamespace(state=self.p.state,inputs={})
        p.file=lambda path:EvidenceProvider.file(p,path)
        return p

    def test_content_addressed_provider_paths_refuse_fifo_symlink_and_oversized(self):
        p=self.live_reader();data=b'fixed';digest=contract.sha(data)
        for directory,name,limit_module,limit_name,read in (
            ('plan-scope-proof-files',digest,proofs,'MEMBER_LIMIT',
             lambda:proofs.read_member(p,dict(evidence_url=proofs.PROOF_PREFIX+digest,evidence_sha256=digest))),
            ('plan-scope-artifacts',digest+'.json',contract,'MAX_TOTAL_BYTES',
             lambda:contract.read_artifact(p,contract.PREFIX+digest))):
            folder=p.state/directory;folder.mkdir(exist_ok=True);path=folder/name
            for kind in ('fifo','symlink','oversized'):
                with self.subTest(directory=directory,kind=kind):
                    path.unlink(missing_ok=True)
                    if kind=='fifo':os.mkfifo(path)
                    elif kind=='symlink':path.symlink_to(p.state/'outside')
                    else:path.write_bytes(data)
                    with patch.object(limit_module,limit_name,1),self.assertRaises((ValueError,OSError)):
                        read()
                    self.assertNotIn(str(path),p.inputs)
            path.unlink();path.write_bytes(data)
            self.assertEqual(read(),data);self.assertEqual(p.inputs[str(path)],data)

    def test_content_addressed_provider_rejects_symbolic_ancestor(self):
        p=self.live_reader();digest=contract.sha(b'fixed')
        outside=p.state/'outside';outside.mkdir();(outside/digest).write_bytes(b'fixed')
        (p.state/'plan-scope-proof-files').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError):
            proofs.read_member(p,dict(evidence_url=proofs.PROOF_PREFIX+digest,evidence_sha256=digest))
        self.assertEqual(p.inputs,{})

    def test_replay_uses_only_recorded_bytes_even_when_live_file_is_fifo(self):
        data=b'captured';digest=contract.sha(data);path=self.p.state/'plan-scope-proof-files'/digest
        path.parent.mkdir();os.mkfifo(path)
        replay=Replay.__new__(Replay);replay.state=self.p.state;replay.inputs={}
        captured={str(path):data};replay.snapshots=SimpleNamespace(read=lambda key:captured[key])
        ref=dict(evidence_url=proofs.PROOF_PREFIX+digest,evidence_sha256=digest)
        with patch.object(storage,'read_regular',side_effect=AssertionError('live read during replay')):
            self.assertEqual(proofs.read_member(replay,ref),data)
        self.assertEqual(replay.inputs[str(path)],data)
        captured[str(path)]=b'tampered'
        with self.assertRaisesRegex(ValueError,'bytes/hash'):proofs.read_member(replay,ref)

    def test_existing_retention_target_fifo_refuses_without_opening_for_write(self):
        path=self.p.state/'target';os.mkfifo(path)
        with self.assertRaisesRegex(ValueError,'not regular'):storage.immutable(path,b'fixed')
