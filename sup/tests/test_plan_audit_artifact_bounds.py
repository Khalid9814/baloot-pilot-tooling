"""Bounded, no-follow captures at retained plan-audit consumers."""
import copy
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import stat
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from plan_records import sha

EXPECTED_ARTIFACT_LIMIT=2*1024*1024
EXPECTED_TRANSCRIPT_LIMIT=16*1024*1024


class AuditArtifactBounds(unittest.TestCase):
    def setUp(self):
        self.fixture=getattr(importlib.import_module('sup.tests.test_enforce_0c_audit'),'CaseI')()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.root=self.fixture.root
        self.a=self.fixture.a

    def verify(self,*args,**kwargs):
        return self.fixture.verify(*args,**kwargs)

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

    def test_verify_rejects_oversized_retained_artifact(self):
        raw=json.dumps({'padding':'x'*EXPECTED_ARTIFACT_LIMIT}).encode()
        self.assertGreater(len(raw),EXPECTED_ARTIFACT_LIMIT)
        self.assertIsInstance(json.loads(raw),dict)
        (self.root/'artifact.json').write_bytes(raw)
        with self.assertRaisesRegex(ValueError,'bounded audit input refused'):
            self.verify(recompute=None)

    def test_verify_rejects_symlink_retained_artifact(self):
        target=self.root/'valid.json';target.write_text(json.dumps(self.a))
        (self.root/'artifact.json').unlink();(self.root/'artifact.json').symlink_to(target)
        with self.assertRaisesRegex(ValueError,'bounded audit input refused'):
            self.verify(recompute=None)

    def test_verify_converts_real_deep_retained_json_recursion_to_value_error(self):
        (self.root/'artifact.json').write_text('['*10000+'0'+']'*10000)
        with self.assertRaisesRegex(ValueError,'bounded audit input refused') as caught:
            self.verify(recompute=None)
        self.assertIsInstance(caught.exception,ValueError)

    @unittest.skipUnless(hasattr(os,'mkfifo'),'FIFO is unavailable')
    def test_audit_bytes_rejects_prefilled_open_rw_fifo(self):
        from plan_audit import audit_bytes,MAX_AUDIT_ARTIFACT_BYTES
        fifo=self.root/'audit.fifo';os.mkfifo(fifo)
        fd=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
        try:
            payload=b'{"valid":true}'
            os.write(fd,payload)
            actual_fstat=os.fstat
            def fifo_stat(target_fd):
                info=actual_fstat(target_fd)
                if stat.S_ISFIFO(info.st_mode):
                    return SimpleNamespace(st_mode=stat.S_IFIFO|0o600,st_size=len(payload),st_dev=info.st_dev,
                                           st_ino=info.st_ino,st_mtime_ns=info.st_mtime_ns,st_ctime_ns=info.st_ctime_ns)
                return info
            with patch('plan_audit.os.fstat',side_effect=fifo_stat):
                with self.assertRaisesRegex(ValueError,'bounded audit input refused'):
                    audit_bytes(fifo,MAX_AUDIT_ARTIFACT_BYTES)
        finally:os.close(fd)

    @unittest.skipUnless(hasattr(os,'mkfifo'),'FIFO is unavailable')
    def test_audit_bytes_nonblocking_no_writer_fifo_refuses_in_subprocess(self):
        from plan_audit import MAX_AUDIT_ARTIFACT_BYTES
        fifo=self.root/'unopened.fifo';os.mkfifo(fifo)
        code=('import sys;sys.path.insert(0,sys.argv[1]);'
              'from plan_audit import audit_bytes,MAX_AUDIT_ARTIFACT_BYTES;'
              'audit_bytes(sys.argv[2],MAX_AUDIT_ARTIFACT_BYTES)')
        try:
            result=subprocess.run([sys.executable,'-B','-c',code,str(Path(__file__).resolve().parents[1]),str(fifo)],
                                  capture_output=True,text=True,timeout=10,
                                  env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        except subprocess.TimeoutExpired:
            self.fail('audit_bytes blocked opening a FIFO without a writer')
        self.assertNotEqual(result.returncode,0)

    def test_main_rejects_valid_json_non_object_artifact(self):
        (self.root/'artifact.json').write_text('[]')
        result=self._cli()
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.count('bounded audit input refused'),1)
        self.assertNotIn('Traceback',result.stderr)

    def test_verify_at_limit_transcript_has_no_bounded_refusal(self):
        raw=b'x'*EXPECTED_TRANSCRIPT_LIMIT
        (self.root/'transcript.log').write_bytes(raw);self.a['transcript_sha256']=sha(raw)
        self.fixture.receipt();self.fixture.write_artifact()
        self.assertTrue(self.verify())

if __name__=='__main__':unittest.main()
