"""Descriptor, size and identity boundaries for primary evidence verification."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[2]
CLI=ROOT/'sup/primary_evidence.py'


class PrimaryEvidenceIdentityBounds(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.evidence=self.root/'evidence.md'
        self.evidence.write_bytes(b'gate transcript\n')
        self.head='a'*40
        self.pr='296'
        self.sidecar=Path(str(self.evidence)+'.identity.json')
        self.bind()

    def bind(self):
        record=dict(version=1,pr=int(self.pr),head=self.head,run='run-1',
                    sha256=__import__('hashlib').sha256(self.evidence.read_bytes()).hexdigest())
        self.sidecar.write_text(json.dumps(record,separators=(',',':')))

    def cli(self,*,head=None):
        env=dict(os.environ)
        env.pop('GIT_DIR',None);env.pop('GIT_WORK_TREE',None)
        return subprocess.run([sys.executable,'-B',str(CLI),'verify',str(self.evidence),
                               self.pr,head or self.head],capture_output=True,text=True,
                              timeout=10,env=env)

    def refuses(self,message,*,head=None):
        result=self.cli(head=head)
        self.assertNotEqual(result.returncode,0,result.stdout)
        self.assertIn(message,result.stderr)

    def test_valid_binding_and_exact_sidecar_limit_succeed(self):
        result=self.cli()
        self.assertEqual(result.returncode,0,result.stderr)
        self.sidecar.write_bytes(self.sidecar.read_bytes()+b' '*(4096-self.sidecar.stat().st_size))
        result=self.cli()
        self.assertEqual(self.sidecar.stat().st_size,4096)
        self.assertEqual(result.returncode,0,result.stderr)

    def test_wrong_identity_and_changed_or_empty_evidence_refuse(self):
        self.refuses('primary evidence missing/stale/unbound',head='b'*40)
        self.evidence.write_bytes(b'changed')
        self.refuses('primary evidence missing/stale/unbound')
        self.evidence.write_bytes(b'  \n')
        self.bind()
        self.refuses('primary evidence missing/stale/unbound')

    def test_missing_sidecar_and_malformed_or_invalid_schema_refuse(self):
        self.sidecar.unlink()
        self.refuses('identity sidecar missing')
        self.sidecar.write_text('{')
        self.refuses('identity sidecar malformed JSON')

    def test_valid_json_non_object_sidecar_refuses_with_schema_message(self):
        self.sidecar.write_text('[]')
        self.refuses('identity sidecar malformed schema')

    def test_truthy_non_string_run_refuses_as_unbound(self):
        record=json.loads(self.sidecar.read_text())
        record['run']=5
        self.sidecar.write_text(json.dumps(record,separators=(',',':')))
        self.refuses('primary evidence missing/stale/unbound')

    def test_symlink_fifo_and_nonregular_sidecars_refuse_without_blocking(self):
        real=self.root/'real.json'
        real.write_bytes(self.sidecar.read_bytes())
        self.sidecar.unlink();self.sidecar.symlink_to(real)
        self.refuses('identity sidecar symlink refused')
        self.sidecar.unlink();self.sidecar.mkdir()
        self.refuses('identity sidecar nonregular file refused')
        self.sidecar.rmdir()
        os.mkfifo(self.sidecar)
        self.refuses('identity sidecar nonregular file refused')

    def test_valid_schema_oversized_sidecar_refuses_at_cap(self):
        original=self.sidecar.read_bytes()
        self.sidecar.write_bytes(original+b' '*(4097-len(original)))
        self.refuses('identity sidecar oversized')

    def test_evidence_is_also_a_bounded_regular_nofollow_file(self):
        original=self.evidence.read_bytes()
        target=self.root/'real-evidence'
        target.write_bytes(original)
        self.evidence.unlink();self.evidence.symlink_to(target)
        self.refuses('primary evidence symlink refused')
        self.evidence.unlink();os.mkfifo(self.evidence)
        self.refuses('primary evidence nonregular file refused')
        self.evidence.unlink();self.evidence.write_bytes(b'x'*(32*1024*1024+1))
        self.bind()
        self.refuses('primary evidence oversized')

    def test_dangling_claim_snapshot_symlink_refuses_but_absence_succeeds(self):
        result=self.cli()
        self.assertEqual(result.returncode,0,result.stderr)
        (self.root/f'.claim-install-{self.pr}.json').symlink_to(self.root/'missing-target')
        self.refuses('claim snapshot recovery required')


if __name__=='__main__':
    unittest.main()
