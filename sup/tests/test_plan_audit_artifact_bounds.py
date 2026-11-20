"""Bounded, no-follow captures at retained plan-audit consumers."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from sup.tests.test_enforce_0c_audit import CaseI

EXPECTED_ARTIFACT_LIMIT=2*1024*1024
EXPECTED_TRANSCRIPT_LIMIT=16*1024*1024


class AuditArtifactBounds(CaseI):
    def _cli(self):
        return subprocess.run([sys.executable,'-B',str(Path(__file__).resolve().parents[1]/'plan_audit.py'),
                               '--replay',str(self.root)],capture_output=True,text=True,timeout=30,
                              env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})

    def test_verify_rejects_oversized_transcript_with_bounded_message(self):
        (self.root/'transcript.log').write_bytes(b'x'*(EXPECTED_TRANSCRIPT_LIMIT+1))
        with self.assertRaisesRegex(ValueError,'bounded audit input refused'):
            self.verify()

    def test_verify_rejects_symlink_transcript_with_bounded_message(self):
        target=self.root/'target.log';target.write_bytes(b'transcript')
        (self.root/'transcript.log').unlink();(self.root/'transcript.log').symlink_to(target)
        with self.assertRaisesRegex(ValueError,'bounded audit input refused'):
            self.verify()

    def test_replay_cli_rejects_oversized_artifact_with_bounded_message(self):
        (self.root/'artifact.json').write_bytes(b' '* (EXPECTED_ARTIFACT_LIMIT+1))
        result=self._cli()
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.count('bounded audit input refused'),1)

    def test_replay_cli_rejects_symlink_artifact_with_bounded_message(self):
        target=self.root/'valid.json';target.write_text(json.dumps(self.a))
        (self.root/'artifact.json').unlink();(self.root/'artifact.json').symlink_to(target)
        result=self._cli()
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.count('bounded audit input refused'),1)

    def test_replay_cli_converts_deep_json_recursion_to_refusal(self):
        (self.root/'artifact.json').write_text('['*10000+'0'+']'*10000)
        result=self._cli()
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.count('bounded audit input refused'),1)

    def test_replay_cli_at_limit_artifact_has_no_bounded_refusal(self):
        value=copy.deepcopy(self.a);value['padding']=''
        raw=json.dumps(value,separators=(',',':')).encode()
        value['padding']='x'*(EXPECTED_ARTIFACT_LIMIT-len(raw))
        raw=json.dumps(value,separators=(',',':')).encode()
        self.assertEqual(len(raw),EXPECTED_ARTIFACT_LIMIT)
        (self.root/'artifact.json').write_bytes(raw)
        result=self._cli()
        self.assertNotIn('bounded audit input refused',result.stderr)

    def test_verify_at_limit_transcript_has_no_bounded_refusal(self):
        raw=b'x'*EXPECTED_TRANSCRIPT_LIMIT
        (self.root/'transcript.log').write_bytes(raw);self.a['transcript_sha256']=sha(raw)
        self.receipt();self.write_artifact()
        try:self.verify()
        except ValueError as error:self.assertNotIn('bounded audit input refused',str(error))


from plan_records import sha

if __name__=='__main__':unittest.main()
