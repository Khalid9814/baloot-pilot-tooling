"""Byte caps and capture reuse for review CLI evidence."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
import review_contract as contract


class ReviewContractBounds(unittest.TestCase):
    def run_main(self, comment, deployment, state='state'):
        argv=['review_contract.py','publish','--state',str(state),'--pr','7','--head','a'*40,
              '--comment',str(comment),'--deployment',str(deployment)]
        with patch.object(sys,'argv',argv), patch.object(contract,'publish') as publish:
            from io import StringIO
            import contextlib
            stderr=StringIO()
            with contextlib.redirect_stderr(stderr):
                code=contract.main()
            return code,stderr.getvalue(),publish

    def test_cli_refuses_oversized_valid_comment_before_publication(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);comment=root/'comment';deployment=root/'deployment'
            comment.write_bytes(b'{"body":"ok"}'+b' '*contract.MAX_REVIEW_COMMENT_BYTES)
            deployment.write_text('{}')
            code,stderr,publish=self.run_main(comment,deployment)
            self.assertEqual(code,1);self.assertEqual(stderr,'review contract refused: '+contract.COMMENT_REFUSAL+'\n')
            publish.assert_not_called()

    def test_comment_and_deployment_capture_reuse_after_path_replacement(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);comment=root/'comment';deployment=root/'deployment'
            original_comment={'body':'original'};original_deployment={'attempt':'original'}
            comment.write_text(json.dumps(original_comment));deployment.write_text(json.dumps(original_deployment))
            from review_inputs import capture
            def replacing_capture(*args,**kwargs):
                raw=capture(*args,**kwargs)
                Path(args[0]).write_text(json.dumps({'body':'replacement'} if args[2]==contract.COMMENT_REFUSAL
                                                    else {'attempt':'replacement'}))
                return raw
            with patch('review_inputs.capture',side_effect=replacing_capture):
                code,stderr,publish=self.run_main(comment,deployment)
            self.assertEqual((code,stderr),(0,''))
            self.assertEqual(publish.call_args.args[3:],(original_comment,original_deployment))

    def test_comment_symlink_to_valid_object_refused(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);target=root/'target';leaf=root/'comment'
            target.write_text('{"body":"valid"}');leaf.symlink_to(target);deployment=root/'deployment';deployment.write_text('{}')
            code,stderr,publish=self.run_main(leaf,deployment)
            self.assertEqual((code,stderr),(1,'review contract refused: '+contract.COMMENT_REFUSAL+'\n'))
            publish.assert_not_called()

    def test_comment_parser_rejects_invalid_nonobject_and_deep_json(self):
        for raw in (b'\xff',b'[]',b'['*100000):
            with self.subTest(length=len(raw)),tempfile.TemporaryDirectory() as d:
                root=Path(d);comment=root/'comment';deployment=root/'deployment'
                comment.write_bytes(raw);deployment.write_text('{}')
                code,stderr,publish=self.run_main(comment,deployment)
                self.assertEqual((code,stderr),(1,'review contract refused: '+contract.COMMENT_REFUSAL+'\n'))
                publish.assert_not_called()

    def test_comment_exact_limit_control_reaches_publish(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);comment=root/'comment';deployment=root/'deployment'
            prefix=b'{"x":"';suffix=b'"}';comment.write_bytes(prefix+b'a'*(contract.MAX_REVIEW_COMMENT_BYTES-len(prefix)-len(suffix))+suffix)
            deployment.write_text('{}')
            code,stderr,publish=self.run_main(comment,deployment)
            self.assertEqual((code,stderr),(0,''));publish.assert_called_once()

    def test_cli_refuses_missing_comment_and_deployment_cleanly(self):
        for missing,expected in (('comment',contract.COMMENT_REFUSAL),('deployment',contract.DEPLOYMENT_REFUSAL)):
            with self.subTest(missing=missing):
                argv=['review_contract.py','publish','--state','state','--pr','7','--head','a'*40]
                if missing!='comment':argv.extend(['--comment','comment.json'])
                if missing!='deployment':argv.extend(['--deployment','deployment.json'])
                with patch.object(sys,'argv',argv),patch.object(contract,'publish') as publish:
                    from io import StringIO
                    import contextlib
                    stderr=StringIO()
                    with contextlib.redirect_stderr(stderr):code=contract.main()
                self.assertEqual((code,stderr.getvalue()),(1,'review contract refused: '+expected+'\n'))
                publish.assert_not_called()

    def test_deployment_reader_resolves_symlinked_ancestors(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);real=root/'real';real.mkdir();target=real/'record';target.write_text('{"ok":true}')
            alias=root/'alias';alias.symlink_to(real,target_is_directory=True)
            self.assertEqual(contract.read_deployment_json(alias/'record'),{'ok':True})

    def test_cli_deployment_argument_rejects_symlink_leaf(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);state=root/'state';directory=state/'review-deployments';directory.mkdir(parents=True)
            target=directory/'owned.json';leaf=root/'deployment.json'
            deployment=dict(pr=7,head='a'*40,attempt='owned',base='b'*40,input_sha256='c'*64,
                            session='session',policy_sha256='d'*64,lessons_sha256='e'*64)
            target.write_text(json.dumps(deployment));leaf.symlink_to(target)
            comment=root/'comment.json';comment.write_text(json.dumps({'id':8,'body':'valid'}))
            code,stderr,publish=self.run_main(comment,leaf,state)
            self.assertEqual((code,stderr),(1,'review contract refused: '+contract.DEPLOYMENT_REFUSAL+'\n'))
            publish.assert_not_called()

    def test_cli_deployment_argument_rejects_deep_json(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);comment=root/'comment.json';deployment=root/'deployment.json'
            comment.write_text(json.dumps({'id':8,'body':'valid'}))
            deployment.write_text('['*10000+'0'+']'*10000)
            code,stderr,publish=self.run_main(comment,deployment)
            self.assertEqual((code,stderr),(1,'review contract refused: '+contract.DEPLOYMENT_REFUSAL+'\n'))
            publish.assert_not_called()


if __name__=='__main__':unittest.main()
