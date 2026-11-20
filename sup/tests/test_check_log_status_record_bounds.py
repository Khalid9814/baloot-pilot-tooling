import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
CLI=ROOT/'sup'/'check_log_status.py'
HEAD='a'*40

class CheckLogStatusRecordBounds(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.state=self.root/'state';self.state.mkdir()
        self.status=self.root/'status.json'
        self.receipt=self.state/f'log-wait-7-{HEAD}.json'
        self.write_status()

    def write_status(self,raw=None):
        self.status.write_bytes(raw if raw is not None else json.dumps({'head':HEAD,'jobs':[{'available':False}]}).encode())

    def write_receipt(self,raw=None):
        self.receipt.write_bytes(raw if raw is not None else json.dumps({'head':HEAD,'started':time.time()}).encode())

    def run_cli(self,status=None,timeout=2):
        env=dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0')
        return subprocess.run([sys.executable,'-B',str(CLI),str(self.state),'7',HEAD,str(status or self.status)],
                              cwd=ROOT,env=env,capture_output=True,text=True,timeout=timeout)

    def assert_refused(self,result,reason):
        self.assertEqual(result.returncode,1,result.stderr)
        self.assertIn(reason,result.stderr)
        self.assertNotIn('Traceback',result.stderr)

    def test_status_symlink_refused(self):
        target=self.root/'target.json';target.write_bytes(self.status.read_bytes())
        self.status.unlink();self.status.symlink_to(target)
        self.write_receipt()
        self.assert_refused(self.run_cli(),'status record is a symlink')

    def test_receipt_symlink_refused(self):
        target=self.root/'target.json';target.write_text(json.dumps({'head':HEAD,'started':time.time()}))
        self.receipt.symlink_to(target)
        self.assert_refused(self.run_cli(),'receipt record is a symlink')

    def test_fifo_status_and_receipt_are_unavailable(self):
        fifo=self.root/'fifo-status';os.mkfifo(fifo)
        self.assert_refused(self.run_cli(fifo,timeout=.5),'status record is not regular')
        os.mkfifo(self.receipt)
        self.assert_refused(self.run_cli(timeout=.5),'receipt record is not regular')

    def test_dangling_receipt_symlink_is_refused(self):
        self.receipt.symlink_to(self.root/'missing-target')
        self.assert_refused(self.run_cli(),'receipt record is a symlink')

    def test_exact_limit_and_limit_plus_one_for_both_records(self):
        base=json.dumps({'head':HEAD,'jobs':[{'available':False}]}).encode()
        self.write_status(base+b' '*(65536-len(base)))
        self.assertEqual(self.run_cli().returncode,0)
        self.write_status(base+b' '*(65537-len(base)))
        self.assert_refused(self.run_cli(),'status record too large')
        receipt=json.dumps({'head':HEAD,'started':time.time()}).encode()
        self.write_status()
        self.write_receipt(receipt+b' '*(65536-len(receipt)))
        self.assertEqual(self.run_cli().returncode,0)
        self.write_receipt(receipt+b' '*(65537-len(receipt)))
        self.assert_refused(self.run_cli(),'receipt record too large')

    def test_malformed_and_wrong_shape_for_status_and_receipt(self):
        for raw,reason in ((b'{','status record malformed JSON'),(b'[]','status record wrong shape'),
                           (json.dumps({'head':HEAD,'jobs':[{'available':'false'}]}).encode(),
                            'status record wrong shape')):
            self.write_status(raw)
            self.assert_refused(self.run_cli(),reason)
        for raw,reason in ((b'{','receipt record malformed JSON'),(b'[]','receipt record wrong shape'),
                           (json.dumps({'head':HEAD,'started':'now'}).encode(),'receipt record wrong shape')):
            self.write_status();self.write_receipt(raw)
            self.assert_refused(self.run_cli(),reason)

    def test_absent_receipt_is_created_and_same_head_waits(self):
        result=self.run_cli()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertTrue(self.receipt.is_file())
        self.assertEqual(json.loads(self.receipt.read_text())['head'],HEAD)

if __name__=='__main__':unittest.main()
