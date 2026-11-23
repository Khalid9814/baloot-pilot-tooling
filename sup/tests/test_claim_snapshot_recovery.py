"""F15: second-file failures preserve complete previous claim state."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import claim_snapshot as claim
import primary_evidence


class ClaimSnapshot(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.state=self.root/'state';self.state.mkdir()
        self.names=['evidence-7.md','evidence-7.md.identity.json','fixcount-7']
        self.old={n:('old '+n).encode() for n in self.names}
        for n,b in self.old.items():(self.state/n).write_bytes(b)
        rows={}
        for n in self.names:
            b=('new '+n).encode();rows[n]=dict(data=base64.b64encode(b).decode(),sha256=claim.digest(b),mtime_ns=time.time_ns()+10**9)
        self.snapshot=self.root/'snapshot.json';self.records=rows;self.save_snapshot()

    def save_snapshot(self):
        self.snapshot.write_text(json.dumps(dict(pr='7',records=self.records,sha256=claim.digest(json.dumps(self.records,sort_keys=True).encode()))))

    def test_success_installs_all_members(self):
        claim.install(self.snapshot,self.state,7)
        for n in self.names:self.assertEqual((self.state/n).read_bytes(),claim.decode(self.records[n]))
        self.assertFalse((self.state/'.claim-install-7.json').exists())

    def test_failure_at_each_replacement_rolls_back_every_member(self):
        original=claim.os.replace
        for target in self.names:
            with self.subTest(target=target):
                failed=False
                def replace(src,dst):
                    nonlocal failed
                    if Path(dst).name==target and not failed:
                        failed=True;raise OSError('injected install failure')
                    return original(src,dst)
                with patch.object(claim.os,'replace',side_effect=replace),self.assertRaises(OSError):
                    claim.install(self.snapshot,self.state,7)
                for n,b in self.old.items():self.assertEqual((self.state/n).read_bytes(),b)
                self.assertFalse((self.state/'.claim-install-7.json').exists())

    def test_failed_rollback_keeps_recovery_bytes_and_blocks_evidence(self):
        original=claim.os.replace
        def replace(src,dst):
            if Path(dst).name==self.names[1]:raise OSError('persistent write failure')
            return original(src,dst)
        with patch.object(claim.os,'replace',side_effect=replace),self.assertRaises(OSError):claim.install(self.snapshot,self.state,7)
        journal=self.state/'.claim-install-7.json';self.assertTrue(journal.exists())
        before=json.loads(journal.read_text())['before']
        for n,b in self.old.items():self.assertEqual(claim.decode(before[n]),b)
        with self.assertRaisesRegex(ValueError,'recovery required'):primary_evidence.verify(self.state/self.names[0],7,'a'*40)
        claim.install(self.snapshot,self.state,7);self.assertFalse(journal.exists())
        for n in self.names:self.assertEqual((self.state/n).read_bytes(),claim.decode(self.records[n]))

    def test_reentry_recovers_crash_before_validating_new_input(self):
        before={n:claim.capture(self.state/n) for n in self.names}
        claim.save(self.state/'.claim-install-7.json',dict(version=1,pr='7',before=before),durable=True)
        (self.state/self.names[0]).write_text('interrupted new evidence')
        self.snapshot.write_text('invalid')
        with self.assertRaises(ValueError):claim.install(self.snapshot,self.state,7)
        for n,b in self.old.items():self.assertEqual((self.state/n).read_bytes(),b)

    def test_invalid_final_payload_member_has_no_partial_effect(self):
        self.records[self.names[-1]]['sha256']='0'*64;self.save_snapshot()
        with self.assertRaises(ValueError):claim.install(self.snapshot,self.state,7)
        for n,b in self.old.items():self.assertEqual((self.state/n).read_bytes(),b)

    def test_claim_refresh_retains_unpublished_worker_notes(self):
        name='repair-notes-7.md';raw=b'worker self-check failure before sync'
        (self.state/name).write_bytes(raw)
        self.records[name]=None;self.save_snapshot()
        claim.install(self.snapshot,self.state,7)
        self.assertEqual((self.state/name).read_bytes(),raw)
        self.assertFalse((self.state/'.claim-install-7.json').exists())

    def test_claim_refresh_combines_notes_idempotently_and_rolls_back(self):
        name='repair-notes-7.md';local=b'worker self-check failure';remote=b'central review context'
        (self.state/name).write_bytes(local)
        self.records[name]=dict(data=base64.b64encode(remote).decode(),
                               sha256=claim.digest(remote),mtime_ns=time.time_ns())
        self.save_snapshot();claim.install(self.snapshot,self.state,7)
        combined=(self.state/name).read_bytes()
        self.assertIn(local,combined);self.assertIn(remote,combined)
        claim.install(self.snapshot,self.state,7)
        self.assertEqual((self.state/name).read_bytes(),combined)
        # A later member failure restores the exact original local diagnostics.
        (self.state/name).write_bytes(local)
        self.records=dict([(name,self.records[name])]+[(n,r) for n,r in self.records.items() if n!=name])
        self.save_snapshot();original=claim.write_record;failed=False
        def write(path,row):
            nonlocal failed
            if path.name=='fixcount-7' and not failed:
                failed=True;raise OSError('failure after merged diagnostics')
            return original(path,row)
        with patch.object(claim,'write_record',side_effect=write),self.assertRaises(OSError):
            claim.install(self.snapshot,self.state,7)
        self.assertEqual((self.state/name).read_bytes(),local)

    def test_future_mtime_does_not_override_content_baseline_and_symlinks_refuse(self):
        for n in self.records:self.records[n]['mtime_ns']=0
        self.save_snapshot()
        os.utime(self.state/'evidence-7.md',ns=(4_000_000_000_000_000_000,4_000_000_000_000_000_000))
        claim.install(self.snapshot,self.state,7)
        self.assertEqual((self.state/'evidence-7.md').read_bytes(),claim.decode(self.records['evidence-7.md']))
        p=self.state/self.names[1];p.unlink();p.symlink_to(self.snapshot)
        with self.assertRaises(ValueError):claim.install(self.snapshot,self.state,7)
        self.assertTrue(p.is_symlink())


if __name__=='__main__':unittest.main()
