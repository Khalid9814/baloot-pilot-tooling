"""Bounded, single-snapshot peer receipt input checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import sync_result

SCRIPT=SUP/'sync_result.py'
ATTEMPT='a'*32
DIGEST='b'*64

def response(**changes):
    peer=dict(attempt=ATTEMPT,deferred=[],expected_hashes={'x':DIGEST},installed_hashes={'x':DIGEST})
    peer.update(changes)
    return {'reconciliation':peer}

class PeerBounds(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.state=self.root/'state';self.state.mkdir()
        self.receipt=self.state/'state-generation.json';self.receipt.write_text('{"received_hashes":{"old":"x"}}')
        self.before=self.receipt.read_bytes()
        self.input=self.root/'remote-installed.json'

    def dispatch(self,path=None):
        env=dict(os.environ,BALOOT_HOST='sknana',BALOOT2_SHADOW='0',BALOOT_STATE=str(self.state),PYTHONPATH=str(SUP))
        env.pop('AP3_LANDED_GENERATION',None)
        return subprocess.run([sys.executable,'-B',str(SCRIPT),'record-peer',str(self.state),str(path or self.input)],
                              cwd=SUP,env=env,text=True,capture_output=True)

    def refuse(self,path,message):
        result=self.dispatch(path)
        self.assertNotEqual(result.returncode,0,result.stdout)
        self.assertEqual(result.stderr.strip().splitlines()[-1],'ValueError: '+message)
        self.assertEqual(self.receipt.read_bytes(),self.before)

    def test_peer_cap_plus_one_refuses_before_json_parse(self):
        limit=128
        raw=json.dumps(response(padding='x'*(limit+500))).encode()
        self.input.write_bytes(raw)
        with patch.object(sync_result,'MAX_SYNC_JSON_BYTES',limit):
            with self.assertRaisesRegex(ValueError,f'peer reconciliation input exceeds {limit} bytes'):
                sync_result.record_peer(self.state,self.input)
        self.assertEqual(self.receipt.read_bytes(),self.before)

    def test_symlink_input_refuses(self):
        target=self.root/'valid';target.write_text(json.dumps(response()))
        self.input.symlink_to(target);self.refuse(self.input,'symlink peer reconciliation input')

    def test_fifo_input_refuses(self):
        os.mkfifo(self.input)
        fd=os.open(self.input,os.O_RDWR|os.O_NONBLOCK)
        try:self.refuse(self.input,'peer reconciliation input is not a regular file')
        finally:os.close(fd)

    def test_path_replacement_after_snapshot_uses_captured_bytes(self):
        first=response(expected_hashes={'first':DIGEST},installed_hashes={'first':DIGEST})
        second=response(expected_hashes={'second':DIGEST},installed_hashes={'second':DIGEST})
        self.input.write_text(json.dumps(first));replacement=self.root/'replacement';replacement.write_text(json.dumps(second))
        original_inode=self.input.stat().st_ino;replacement_inode=replacement.stat().st_ino
        self.assertNotEqual(original_inode,replacement_inode)
        real_close=os.close;replaced=False
        def close(fd):
            nonlocal replaced
            try:matches=os.fstat(fd).st_ino==original_inode
            except OSError:matches=False
            real_close(fd)
            if matches and not replaced:
                os.replace(replacement,self.input);replaced=True
        with patch.object(sync_result.os,'close',close):sync_result.record_peer(self.state,self.input)
        self.assertTrue(replaced)
        self.assertEqual(self.input.stat().st_ino,replacement_inode)
        row=json.loads(self.receipt.read_text())
        self.assertEqual(row['peer']['expected_hashes'],{'first':DIGEST})
        self.assertEqual(row['received_hashes'],{'old':'x','first':DIGEST})

    def test_invalid_peer_shapes_refuse_without_receipt_write(self):
        cases=[
            ('root list',[]),('nested list',{'reconciliation':[]}),
            ('missing reconciliation',{}),('missing attempt',{'reconciliation':dict(deferred=[],expected_hashes={},installed_hashes={})}),
            ('missing deferred',response_without('deferred')),('missing expected',response_without('expected_hashes')),
            ('missing installed',response_without('installed_hashes')),
            ('attempt',response(attempt='A'*32)),('deferred type',response(deferred='x')),
            ('deferred item',response(deferred=[1])),('deferred duplicate',response(deferred=['x','x'])),
            ('expected type',response(expected_hashes=[])),('installed type',response(installed_hashes=[])),
            ('expected value',response(expected_hashes={'x':'z'*63})),('installed value',response(installed_hashes={'x':3})),
        ]
        for name,value in cases:
            with self.subTest(shape=name):
                self.input.write_text(json.dumps(value));self.refuse(self.input,'malformed peer reconciliation')

    def test_deep_json_refuses(self):
        self.input.write_text('['*20000+'0'+']'*20000)
        self.refuse(self.input,'malformed peer reconciliation')

    def test_valid_producer_response_projects_fields_and_acknowledges_hash(self):
        peer=response();peer['reconciliation']['extra']='ignored'
        self.input.write_text(json.dumps(peer));result=self.dispatch()
        self.assertEqual(result.returncode,0,result.stderr)
        row=json.loads(self.receipt.read_text())
        self.assertEqual(row['peer'],response()['reconciliation'])
        self.assertEqual(row['received_hashes'],{'old':'x','x':DIGEST})

def response_without(key):
    value=response();del value['reconciliation'][key];return value

if __name__=='__main__':unittest.main()
