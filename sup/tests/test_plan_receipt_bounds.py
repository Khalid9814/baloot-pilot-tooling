import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_receipt
import plan_legacy_receipt
from sup.tests.plan_receipt_fixture import Qualification,ROOT
from sup.tests.test_plan_enforcement import PN


class ReceiptFixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.source=self.root/'pilot-file';self.source.write_bytes(b'fixture')
        plan=json.dumps({'slices':[{'slice_id':'S1','order':1,'kind':'PR'}]}).encode()
        self.q=Qualification(self.root/'qualification',plan,files=[self.source],pilot=ROOT,legacy=[])
        approved=patch.object(plan_receipt,'APPROVED',self.q.approved_sha256);approved.start();self.addCleanup(approved.stop)

    def read(self,url):
        cid=int(url.rsplit('-',1)[1]);return self.q.comments[cid]['body'].encode()

    def verify(self,doc=None,read=None):
        path=self.root/'receipt.json';path.write_text(json.dumps(self.q.document if doc is None else doc))
        return plan_receipt.verify(path,[self.source],read or self.read)

    def set_artifact(self,entry,raw):
        url=entry.get('url',entry.get('evidence'));cid=int(url.rsplit('-',1)[1]);self.q.comments[cid]['body']=raw.decode()
        entry['sha256']=hashlib.sha256(raw).hexdigest()


class SnapshotTests(ReceiptFixture):
    def test_snapshot_passed_to_json_without_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'receipt';p.write_text('{}');capture=plan_receipt.snapshot
            def replace(path):
                raw=capture(path);p.write_text('[]');return raw
            with patch.object(plan_receipt,'snapshot',side_effect=replace) as snap:
                result=PN.verify_receipt(p,[])
            self.assertEqual(snap.call_count,1);self.assertIn('receipt is not FINAL',result[0])
            self.assertNotIn('receipt root must be an object',result[0])

    def test_snapshot_passed_to_legacy_without_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'receipt';p.write_text('STATUS: FINAL\n');capture=plan_receipt.snapshot
            def replace(path):
                raw=capture(path);p.write_text('STATUS: DRAFT\n');return raw
            with patch.object(plan_receipt,'snapshot',side_effect=replace) as snap:
                result=PN.verify_receipt(p,[])
            self.assertEqual(snap.call_count,1)
            self.assertNotIn('receipt STATUS is not FINAL',result)

    def test_snapshot_rejects_oversize(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'receipt';raw=json.dumps(self.q.document).encode()
            p.write_bytes(raw+b' '*(plan_receipt.RECEIPT_BYTES+1-len(raw)))
            with self.assertRaisesRegex(ValueError,'^receipt exceeds byte limit$'):plan_receipt.snapshot(p)
            self.assertIn('receipt unreadable: receipt exceeds byte limit',PN.verify_receipt(p,[])[0])

    def test_snapshot_accepts_exact_cap(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'receipt';raw=json.dumps(self.q.document).encode()
            p.write_bytes(raw+b' '*(plan_receipt.RECEIPT_BYTES-len(raw)))
            self.assertEqual(len(plan_receipt.snapshot(p)),plan_receipt.RECEIPT_BYTES)
            self.assertEqual(plan_receipt.verify(p,[self.source],self.read),[])

    def test_symlink_receipt_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/'target';target.write_bytes(b'{}');link=root/'receipt';link.symlink_to(target)
            with self.assertRaisesRegex(ValueError,'^receipt must be a bounded regular file$'):plan_receipt.snapshot(link)

    def test_directory_receipt_refused(self):
        with self.assertRaisesRegex(ValueError,'^receipt must be a bounded regular file$'):
            plan_receipt.snapshot(self.root)

    def test_fifo_receipt_refused_without_writer(self):
        if not hasattr(os,'mkfifo'):self.skipTest('FIFO unavailable')
        p=self.root/'fifo';os.mkfifo(p)
        result=subprocess.run([sys.executable,'-c',
            "import sys;sys.path.insert(0,'sup');import plan_receipt\ntry:plan_receipt.snapshot(sys.argv[1])\nexcept ValueError as e:print(e)",str(p)],
            cwd=ROOT,timeout=3,capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout.strip(),'receipt must be a bounded regular file')

    def test_authority_unreadable_prefix(self):
        result=PN.verify_receipt(self.root,[])
        self.assertIn('receipt unreadable: receipt must be a bounded regular file',result[0])

    def test_authority_deep_root_prefix(self):
        p=self.root/'deep.json';p.write_text('{"a":'*20000+'0'+'}'*20000)
        self.assertIn('receipt unreadable: receipt JSON is too deeply nested',PN.verify_receipt(p,[])[0])

    def test_legacy_reader_uses_supplied_bytes(self):
        p=self.root/'legacy';p.write_text('STATUS: DRAFT\n')
        with patch.object(plan_receipt,'snapshot',side_effect=AssertionError('reopened')):
            result=plan_legacy_receipt.verify_receipt(p,[],[],raw=b'STATUS: FINAL\n')
        self.assertNotIn('receipt unreadable',' '.join(result))

    def test_legacy_reader_rejects_oversize(self):
        p=self.root/'legacy';p.write_bytes(b'x'*(plan_receipt.RECEIPT_BYTES+1))
        self.assertEqual(plan_legacy_receipt.verify_receipt(p,[],[]),
                         ['receipt unreadable: receipt exceeds byte limit'])

    def test_json_root_shape_refused(self):
        self.assertEqual(self.verify([]),['receipt root must be an object'])

    def test_nested_shape_refused(self):
        cases=[]
        def add(path,value,message):
            d=copy.deepcopy(self.q.document);obj=d
            for key in path[:-1]:obj=obj[key]
            obj[path[-1]]=value;cases.append((path[-1],d,message))
        part=self.q.document['parts'][0]
        add(('files',),[], 'receipt.files must be an object')
        add(('parts',),{},'receipt.parts must be a list')
        add(('parts',0),0,'receipt.parts[0] must be an object')
        for key,msg in [('author','author'),('assessment','assessment'),('reviews','reviews')]:
            d=copy.deepcopy(self.q.document);d['parts'][0][key]={} if key=='reviews' else []
            cases.append((key,d,'receipt.parts[0].'+msg+' must be '+('a list' if key=='reviews' else 'an object')))
        for key in ('reviewer','evidence'):
            d=copy.deepcopy(self.q.document);d['parts'][0]['reviews'][0][key]=[]
            cases.append((key,d,'receipt.parts[0].reviews[0].'+key+' must be an object'))
        d=copy.deepcopy(self.q.document);d['parts'][0]['reviews'][0]=[]
        cases.append(('review',d,'receipt.parts[0].reviews[0] must be an object'))
        add(('cases',),[],'receipt.cases must be an object')
        for key,msg in [('a','receipt.cases.a (halves) must be an object'),
                        ('positive','receipt.cases.a.positive (half) must be an object'),
                        ('negative','receipt.cases.a.negative (half) must be an object')]:
            d=copy.deepcopy(self.q.document)
            if key=='a':d['cases']['a']=[]
            else:d['cases']['a'][key]=[]
            cases.append((key,d,msg))
        for label,doc,message in cases:
            with self.subTest(container=label):self.assertEqual(self.verify(doc),[message])

    def test_review_evidence_root_shape_refused(self):
        d=copy.deepcopy(self.q.document);entry=d['parts'][0]['reviews'][0]['evidence']
        self.set_artifact(entry,b'[]')
        self.assertEqual(self.verify(d),['review evidence root must be an object'])

    def test_case_evidence_root_shape_refused(self):
        d=copy.deepcopy(self.q.document);entry=d['cases']['a']['positive']
        self.set_artifact(entry,b'[]')
        self.assertEqual(self.verify(d),['case evidence root must be an object'])

    def test_review_evidence_deep_json_refused(self):
        d=copy.deepcopy(self.q.document);entry=d['parts'][0]['reviews'][0]['evidence']
        self.set_artifact(entry,b'['*20000)
        self.assertEqual(self.verify(d),['review evidence JSON is too deeply nested'])

    def test_case_evidence_deep_json_refused(self):
        d=copy.deepcopy(self.q.document);entry=d['cases']['a']['positive']
        self.set_artifact(entry,b'['*20000)
        self.assertEqual(self.verify(d),['case evidence JSON is too deeply nested'])

    def test_deep_json_refused_without_traceback(self):
        plan=self.root/'plan.json';plan.write_text('{"slices":[{"slice_id":"S1","order":1,"kind":"PR"}]}')
        receipt=self.root/'deep.json';receipt.write_text('{"a":'*20000+'0'+'}'*20000)
        result=subprocess.run([sys.executable,str(ROOT/'sup/plan-next.py'),'verify-receipt','--plan',str(plan),
            '--receipt',str(receipt)],cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertNotEqual(result.returncode,0);self.assertNotIn('Traceback',result.stderr+result.stdout)
        self.assertIn('receipt JSON is too deeply nested',result.stdout)

    def test_executable_passes_captured_bytes_after_swap(self):
        p=self.root/'receipt';doc={'status':'FINAL','plan_sha256':plan_receipt.APPROVED,'plan_approval':'ledger:test'}
        p.write_text(json.dumps(doc));capture=plan_receipt.snapshot;seen=[]
        class Owner:
            def block(self,ref):return '- 2026-11-11T08:05:41Z OWNER chat PLAN-APPROVAL v53 '+plan_receipt.APPROVED+' Answer verbatim: «اعتمد الخطة»'
            def current(self,*args):pass
        def replace(path):
            raw=capture(path);p.write_text('{}');return raw
        def verify(path,files,read,commit_exists,raw):seen.append(raw);return []
        with patch.object(plan_receipt,'snapshot',side_effect=replace),patch.object(plan_receipt,'verify',side_effect=verify):
            result=plan_receipt.executable({'_source_sha256':plan_receipt.APPROVED},p,[],Owner(),None,None)
        self.assertEqual(result,[]);self.assertEqual(seen,[json.dumps(doc).encode()])

    def test_executable_problems_passes_captured_bytes_after_swap(self):
        p=self.root/'receipt';doc={'status':'FINAL','plan_sha256':plan_receipt.APPROVED,'plan_approval':'ledger:test'}
        p.write_text(json.dumps(doc));capture=plan_receipt.snapshot;seen=[]
        def replace(path):
            raw=capture(path);p.write_text('{}');return raw
        def executable(plan,receipt,files,owner,read,commit_exists,raw=None):seen.append(raw);return []
        class Owner:pass
        with patch.object(PN,'adoption_problems',return_value=[]),patch.object(PN,'owner_start_override',return_value=False),\
             patch.object(PN,'_source_state',self.root,create=True),patch.object(PN,'_source_owner',return_value=Owner(),create=True),\
             patch.object(plan_receipt,'snapshot',side_effect=replace),patch.object(plan_receipt,'executable',side_effect=executable):
            result=PN.executable_problems({'_source_sha256':plan_receipt.APPROVED},p,[self.source])
        self.assertEqual(result,[]);self.assertEqual(seen,[json.dumps(doc).encode()])


if __name__=='__main__':unittest.main()
