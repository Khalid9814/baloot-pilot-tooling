"""Hosted proof-member validation before any generic read; no model effects."""
import json
import os
from pathlib import Path
import socket
import unittest
from unittest.mock import patch
import isolation_audit
from isolate_parts import scope_contract as sc
from sup.tests import test_scoped_analysis_boundary as boundary_fixture


class ScopeProofMemberSafety(unittest.TestCase):
    def fixture(self):
        f=boundary_fixture.ScopedAnalysisBoundary();f.setUp();self.addCleanup(f.doCleanups)
        return f,f.proof()

    def refused_before_reads(self,f,evidence):
        opened=os.open
        with patch.object(isolation_audit,'verify',side_effect=AssertionError('generic proof reader reached')) as verify, \
                patch.object(sc,'bounded_bytes',side_effect=AssertionError('proof/answer read before member validation')), \
                patch.object(sc.os,'open',wraps=opened) as calls:
            with self.assertRaisesRegex(ValueError,'not regular|symlinked|non-directory'):f.verify(evidence)
            verify.assert_not_called()
            self.assertTrue(all(call.args[1]&os.O_DIRECTORY for call in calls.call_args_list))

    def test_every_consumed_member_rejects_symlink_and_fifo_before_reads(self):
        names=('receipt.json','config.json','trace.123','access.json','commands.json','proxy.jsonl',
               'executable-objects.json','analysis-request.json','analysis-response.json','answer.sha256','extra.log')
        for kind in ('symlink','fifo'):
            for name in names:
                with self.subTest(kind=kind,name=name):
                    f,evidence=self.fixture();member=evidence/name
                    raw=member.read_bytes() if member.exists() else b'{}'
                    member.unlink(missing_ok=True)
                    if kind=='symlink':
                        outside=f.root/'outside';outside.write_bytes(raw);member.symlink_to(outside)
                    else:os.mkfifo(member)
                    self.refused_before_reads(f,evidence)

    def test_directory_socket_and_symbolic_evidence_ancestor_refuse_before_reads(self):
        for kind in ('directory','socket','ancestor'):
            with self.subTest(kind=kind):
                f,evidence=self.fixture()
                if kind=='ancestor':
                    alias=f.root/'alias';alias.symlink_to(f.root,target_is_directory=True);evidence=alias/evidence.name
                elif kind=='directory':(evidence/'trace.999').mkdir()
                else:
                    server=socket.socket(socket.AF_UNIX);self.addCleanup(server.close)
                    server.bind(str(evidence/'trace.999'))
                self.refused_before_reads(f,evidence)

    def test_leaf_swap_after_inventory_cannot_follow_link_or_block_on_fifo(self):
        for kind in ('symlink','fifo'):
            with self.subTest(kind=kind):
                f,evidence=self.fixture();member=evidence/'commands.json';outside=f.root/'outside'
                outside.write_bytes(member.read_bytes());opened=os.open;swapped=[]
                def race(path,flags,*args,**kwargs):
                    if path=='commands.json' and not flags&os.O_DIRECTORY:
                        self.assertTrue(flags&os.O_NOFOLLOW);self.assertTrue(flags&os.O_NONBLOCK)
                        member.unlink();swapped.append(True)
                        if kind=='symlink':member.symlink_to(outside)
                        else:os.mkfifo(member)
                    return opened(path,flags,*args,**kwargs)
                with patch.object(sc.os,'open',side_effect=race),patch.object(isolation_audit,'verify') as verify:
                    with self.assertRaises((OSError,ValueError)):f.verify(evidence)
                    self.assertEqual(swapped,[True]);verify.assert_not_called()

    def test_large_regular_legacy_member_keeps_full_verification_and_exact_receipt(self):
        f,evidence=self.fixture()
        (evidence/'launcher-extra.log').write_bytes(b'x'*(sc.REQUEST_LIMIT+1))
        receipt=isolation_audit.seal(evidence,f.cfg,boundary_fixture.RUN,'prove',0,True)
        receipt_raw=(evidence/'receipt.json').read_bytes();config_raw=(evidence/'config.json').read_bytes()
        verify=isolation_audit.verify;seen=[]
        def full(saved):
            saved=Path(saved);seen.append(saved)
            self.assertNotEqual(saved,evidence);self.assertEqual(saved.name,evidence.name)
            self.assertEqual((saved/'config.json').read_bytes(),config_raw)
            self.assertEqual((saved/'receipt.json').read_bytes(),receipt_raw)
            result=verify(saved)
            self.assertEqual(result,receipt)
            return result
        with patch.object(isolation_audit,'verify',side_effect=full):reply=f.verify(evidence)
        self.assertEqual(len(seen),1)
        self.assertEqual(reply['answer'],dict(expected_files=['src/a.py']))
        self.assertEqual(reply['isolation']['receipt_sha256'],sc.digest(receipt_raw))
        self.assertFalse(seen[0].exists())

    def test_post_capture_replacement_cannot_redirect_full_verifier_or_identity_reads(self):
        f,evidence=self.fixture();raw=(evidence/'receipt.json').read_bytes();verify=isolation_audit.verify
        def replace_original(saved):
            for name in ('config.json','receipt.json','trace.123','commands.json','proxy.jsonl'):
                path=evidence/name;path.unlink();os.mkfifo(path)
            return verify(saved)
        with patch.object(isolation_audit,'verify',side_effect=replace_original):reply=f.verify(evidence)
        self.assertEqual(reply['isolation']['receipt_sha256'],sc.digest(raw))
        self.assertEqual(reply['answer'],dict(expected_files=['src/a.py']))
