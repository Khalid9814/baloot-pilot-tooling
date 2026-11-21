"""Bounds and filesystem custody for captured deployment JSON."""
import json
import os
from pathlib import Path
import subprocess
import sys
import stat
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import review_contract as contract
import review_terminal


class DeploymentBounds(unittest.TestCase):
    def deployment(self):
        return dict(pr=7,head='a'*40,attempt='owned',base='b'*40,input_sha256='c'*64,
                    session='session',policy_sha256='d'*64,lessons_sha256='e'*64)

    def publish(self,state,record_path=None):
        deployment=self.deployment();attempt=deployment['attempt']
        body='REVIEW-ATTEMPT: '+attempt+'\nREVIEW-INPUT: '+'c'*64
        comment=dict(id=8,body=body,user={'login':'owner'})
        with patch.object(contract,'eligible',return_value=True),patch.object(contract,'record',return_value={'base':'b'*40}),\
             patch('merge_slot.review_reference',return_value=('ref',8)):
            return contract.publish(state,7,'a'*40,comment,deployment)

    def accepted(self,state,deployment,*,attempt='owned'):
        head='a'*40;inputs='c'*64
        body=('REVIEW-ATTEMPT: '+attempt+'\nREVIEW-INPUT: '+inputs)
        comment=dict(id=8,body=body,user={'login':'owner'})
        reference=['ref',8]
        receipt=dict(version=1,pr=7,head=head,reference=reference,record={'base':'b'*40},publisher='owner',
                     comment_sha256=contract.digest(body),deployment=deployment)
        (Path(state)/'review-publications').mkdir(exist_ok=True)
        (Path(state)/'review-publications'/'8.json').write_text(json.dumps(receipt))
        with patch.object(contract,'eligible',return_value=True),patch.object(contract,'record',return_value={'base':'b'*40}),\
             patch.object(contract,'snapshot',return_value=inputs),patch('merge_slot.review_reference',return_value=tuple(reference)):
            return contract.accepted(state,7,head,comment)

    def test_publish_rejects_symlink_to_valid_matching_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            outside=state/'valid.json';outside.write_text(json.dumps(self.deployment()))
            (directory/'owned.json').symlink_to(outside)
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):self.publish(state)
            self.assertFalse((state/'review-publications').exists())

    @unittest.skipUnless(hasattr(os,'mkfifo'),'FIFO is unavailable')
    def test_reader_rejects_prefilled_open_rw_fifo(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir();fifo=directory/'owned.json';os.mkfifo(fifo)
            deployment=self.deployment();payload=json.dumps(deployment).encode()
            fd=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
            try:
                os.write(fd,payload)
                actual_fstat=os.fstat
                def fifo_stat(target_fd):
                    info=actual_fstat(target_fd)
                    if stat.S_ISFIFO(info.st_mode):
                        return SimpleNamespace(st_mode=stat.S_IFIFO|0o600,st_size=len(payload),st_dev=info.st_dev,
                                               st_ino=info.st_ino,st_mtime_ns=info.st_mtime_ns,st_ctime_ns=info.st_ctime_ns)
                    return info
                actual_read=os.read
                fifo_reads=[]
                def fifo_read(target_fd,size):
                    if stat.S_ISFIFO(actual_fstat(target_fd).st_mode):
                        fifo_reads.append(target_fd)
                        return payload if len(fifo_reads)==1 else b''
                    return actual_read(target_fd,size)
                with patch('review_contract.os.fstat',side_effect=fifo_stat),patch('review_contract.os.read',side_effect=fifo_read):
                    with self.assertRaises(ValueError) as refused:
                        contract.read_deployment_json(fifo,state=state,attempt='owned')
                self.assertEqual(str(refused.exception),contract.DEPLOYMENT_REFUSAL)
                self.assertEqual(fifo_reads,[])
            finally:os.close(fd)

    @unittest.skipUnless(hasattr(os,'mkfifo'),'FIFO is unavailable')
    def test_publish_rejects_fifo_without_hanging(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            fifo=directory/'owned.json';os.mkfifo(fifo)
            code=('import sys;sys.path.insert(0,sys.argv[1]);'
                  'from unittest.mock import patch;import review_contract as c;'
                  'dep=dict(pr=7,head="'+'a'*40+'",attempt="owned",base="'+'b'*40+'",'
                  'input_sha256="'+'c'*64+'",session="s",policy_sha256="'+'d'*64+'",lessons_sha256="'+'e'*64+'");'
                  'comment=dict(id=8,body="REVIEW-ATTEMPT: owned\\nREVIEW-INPUT: '+'c'*64+'",user={"login":"owner"});'
                  'p=patch.object(c,"eligible",return_value=True);p.start();'
                  'q=patch.object(c,"record",return_value={"base":"'+'b'*40+'"});q.start();'
                  'r=patch("merge_slot.review_reference",return_value=("ref",8));r.start();'
                  'c.publish(sys.argv[2],7,"'+'a'*40+'",comment,dep)')
            try:
                result=subprocess.run([sys.executable,'-B','-c',code,str(SUP),str(state)],
                                      capture_output=True,text=True,timeout=3,
                                      env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            except subprocess.TimeoutExpired:
                self.fail('review deployment reader blocked on FIFO without a writer')
            self.assertNotEqual(result.returncode,0)
            self.assertIn(contract.DEPLOYMENT_REFUSAL,result.stderr)
            self.assertTrue(fifo.exists())

    def test_terminal_rejects_traversal_with_valid_matching_target(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            attempt='../outside'
            deployment=self.deployment();deployment['attempt']=attempt
            (state/'outside.json').write_text(json.dumps(deployment))
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):
                review_terminal.collect(state,7,'a'*40,attempt,'c'*64,'session',[])

    def test_terminal_collect_uses_bounded_deployment_reader(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            target=directory/'owned.json';target.write_text(json.dumps(self.deployment()))
            with patch.object(review_terminal,'read_deployment_json',wraps=contract.read_deployment_json) as reader:
                with self.assertRaisesRegex(ValueError,'no trusted terminal completion'):
                    review_terminal.collect(state,7,'a'*40,'owned','c'*64,'session',[])
                reader.assert_called_once()

    def test_deployment_limit_is_literally_65536_bytes(self):
        self.assertEqual(contract.MAX_DEPLOYMENT_BYTES,65536)

    def test_deployment_json_must_be_a_dict(self):
        with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):
            contract._parse_deployment(b'[]')

    def test_accepted_default_path_rejects_oversized_matching_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            deployment=self.deployment();deployment['padding']='x'*contract.MAX_DEPLOYMENT_BYTES
            (directory/'owned.json').write_text(json.dumps(deployment))
            self.assertFalse(self.accepted(state,deployment))

    def test_accepted_default_path_rejects_symlinked_matching_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            deployment=self.deployment();outside=state/'valid.json';outside.write_text(json.dumps(deployment))
            (directory/'owned.json').symlink_to(outside)
            self.assertFalse(self.accepted(state,deployment))

    def test_reader_refuses_symlinked_review_deployments_directory(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);outside=state/'outside';outside.mkdir()
            (outside/'owned.json').write_text(json.dumps(self.deployment()))
            (state/'review-deployments').symlink_to(outside,target_is_directory=True)
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):
                contract.read_deployment_json(contract.deployment_path(state,'owned'),state=state,attempt='owned')

    def test_publish_rejects_oversized_saved_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            deployment=self.deployment();payload=json.dumps(deployment).encode()+b' '*contract.MAX_DEPLOYMENT_BYTES
            (directory/'owned.json').write_bytes(payload)
            from types import SimpleNamespace
            with patch.object(contract.os,'fstat',return_value=SimpleNamespace(st_mode=0o100600,st_size=1)):
                with patch.object(contract,'_parse_deployment',wraps=contract._parse_deployment) as parser:
                    with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):self.publish(state)
                    parser.assert_not_called()
            self.assertFalse((state/'review-publications').exists())

    def test_cli_rejects_oversized_deployment_argument(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'deployment.json';path.write_bytes(b'{"x":"'+b'a'*contract.MAX_DEPLOYMENT_BYTES+b'"}')
            comment=Path(d)/'comment.json';comment.write_text('{}')
            result=subprocess.run([sys.executable,str(SUP/'review_contract.py'),'publish','--state',d,'--pr','7',
                                   '--head','a'*40,'--comment',str(comment),'--deployment',str(path)],
                                  capture_output=True,text=True,timeout=20,
                                  env=dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',PYTHONDONTWRITEBYTECODE='1'))
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertEqual(result.stderr,'review contract refused: '+contract.DEPLOYMENT_REFUSAL+'\n')
            self.assertFalse((Path(d)/'review-publications').exists())

    def test_cli_rejects_traversal_attempt_argument(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);head='a'*40;blocks=state/'review-output-blocks'
            (state/'review-publications').mkdir()
            receipt=dict(pr=7,head=head,deployment={'attempt':'../x'},reference=['ref',8],comment_sha256='f'*64)
            (state/'review-publications'/'8.json').write_text(json.dumps(receipt))
            block=state/'block.txt';block.write_text('owned output')
            result=subprocess.run([sys.executable,str(SUP/'review_contract.py'),'output','--state',d,'--pr','7',
                                   '--head',head,'--attempt','../x','--kind','evidence','--file',str(block)],
                                  capture_output=True,text=True,timeout=10,
                                  env=dict(os.environ,BALOOT_HOST='khalidWorks',BALOOT2_SHADOW='0',PYTHONDONTWRITEBYTECODE='1'))
            self.assertEqual(result.returncode,1,result.stdout+result.stderr)
            self.assertIn('review contract refused:',result.stderr)
            self.assertFalse(any(blocks.rglob('*.json')))

    def test_helper_converts_deep_json_recursion_to_value_error(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'deep.json';path.write_text('['*10000+'0'+']'*10000)
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):contract.read_deployment_json(path)

    def test_helper_accepts_exact_limit_record(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'deployment.json';prefix=b'{"padding":"';suffix=b'"}'
            path.write_bytes(prefix+b'x'*(contract.MAX_DEPLOYMENT_BYTES-len(prefix)-len(suffix))+suffix)
            self.assertEqual(len(path.read_bytes()),contract.MAX_DEPLOYMENT_BYTES)
            self.assertIn('padding',contract.read_deployment_json(path))


if __name__=='__main__':unittest.main()
