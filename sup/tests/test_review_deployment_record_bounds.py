"""Bounds and filesystem custody for captured deployment JSON."""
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
import review_contract as contract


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

    def test_publish_rejects_symlink_to_valid_matching_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            outside=state/'valid.json';outside.write_text(json.dumps(self.deployment()))
            (directory/'owned.json').symlink_to(outside)
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):self.publish(state)
            self.assertFalse((state/'review-publications').exists())

    @unittest.skipUnless(hasattr(os,'mkfifo'),'FIFO is unavailable')
    def test_publish_rejects_fifo_without_hanging(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir();fifo=directory/'owned.json';os.mkfifo(fifo)
            code="import sys;sys.path.insert(0,sys.argv[1]);from review_contract import read_deployment_json;read_deployment_json(sys.argv[2],state=sys.argv[3],attempt='owned')"
            result=subprocess.run([sys.executable,'-B','-c',code,str(SUP),str(fifo),str(state)],
                                  capture_output=True,text=True,timeout=2,
                                  env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
            self.assertNotEqual(result.returncode,0)
            self.assertIn(contract.DEPLOYMENT_REFUSAL,result.stderr)
            self.assertFalse((state/'review-publications').exists())

    def test_publish_rejects_oversized_saved_deployment(self):
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            (directory/'owned.json').write_bytes(b'{"x":"'+b'a'*contract.MAX_DEPLOYMENT_BYTES+b'"}')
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
            self.assertIn(contract.DEPLOYMENT_REFUSAL,result.stderr)
            self.assertFalse((Path(d)/'review-publications').exists())

    def test_terminal_rejects_traversal_with_valid_matching_target(self):
        from review_terminal import collect
        with tempfile.TemporaryDirectory() as d:
            state=Path(d);directory=state/'review-deployments';directory.mkdir()
            (state/'x.json').write_text(json.dumps(dict(pr=7,head='a'*40,attempt='../x',input_sha256='b'*64,session='s')))
            with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):
                collect(state,7,'a'*40,'../x','b'*64,'s',[])
            self.assertFalse((state/'review-terminal').exists())

    def test_helper_converts_deep_json_recursion_to_value_error(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'deep.json';path.write_text('{}')
            with patch.object(contract.json,'loads',side_effect=RecursionError('deep input')):
                with self.assertRaisesRegex(ValueError,contract.DEPLOYMENT_REFUSAL):contract.read_deployment_json(path)

    def test_helper_accepts_exact_limit_record(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'deployment.json';prefix=b'{"padding":"';suffix=b'"}'
            path.write_bytes(prefix+b'x'*(contract.MAX_DEPLOYMENT_BYTES-len(prefix)-len(suffix))+suffix)
            self.assertEqual(len(path.read_bytes()),contract.MAX_DEPLOYMENT_BYTES)
            self.assertIn('padding',contract.read_deployment_json(path))


if __name__=='__main__':unittest.main()
