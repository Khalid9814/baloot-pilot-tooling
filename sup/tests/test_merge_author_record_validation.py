"""CLI regressions for the retained author-assessment overwrite guard."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
HEAD = 'a' * 40
PR = 7
STAMP = '2026-11-12T08:00:00Z'


class RetainedAuthorCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state = self.root / 'state'
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.pr = dict(number=PR, state='open', head={'sha': HEAD}, user={'login': 'author'})
        body = f'Codex autopilot pre-review (APPROVE) on head `{HEAD}`:\nVERDICT: APPROVE\nI checked this head.'
        self.comment = dict(id=11, body=body, html_url=f'https://github.com/Khalid9814/baloot-platform/issues/{PR}#issuecomment-11',
            issue_url=f'https://api.github.com/repos/Khalid9814/baloot-platform/issues/{PR}',
            user={'login': 'author'}, created_at=STAMP, updated_at=STAMP)
        (self.root/'pr.json').write_text(json.dumps(self.pr))
        (self.root/'comments.json').write_text(json.dumps([self.comment]))
        gh = self.bin/'gh'
        gh.write_text('''#!/usr/bin/env python3
import json, os, sys
args=sys.argv[1:]
if args[:1] != ['api'] or ('--method' in args and args[args.index('--method')+1] != 'GET'):
    raise SystemExit('fixture refuses non-GET')
endpoint=next(x for x in args if x.startswith('repos/'))
if endpoint.endswith('/pulls/7'):
    body=json.load(open(os.environ['FIX_PR']))
    print('HTTP/2 200 OK\\r\\nETag: "fixture"\\r\\n\\r\\n'+json.dumps(body))
elif '/issues/7/comments?' in endpoint and '--paginate' not in args:
    body=json.load(open(os.environ['FIX_COMMENTS']))
    print('HTTP/2 200 OK\\r\\n\\r\\n'+json.dumps(body))
elif '/issues/7/comments?' in endpoint and '--paginate' in args:
    body=json.load(open(os.environ['FIX_COMMENTS']))
    print(json.dumps([body]))
else:
    raise SystemExit('unexpected fixture endpoint: '+endpoint)
''')
        gh.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin)+os.pathsep+os.environ['PATH'], FIX_PR=str(self.root/'pr.json'),
            FIX_COMMENTS=str(self.root/'comments.json'), BALOOT_HOST='central', BALOOT2_SHADOW='0', PYTHONDONTWRITEBYTECODE='1')
        self.path = self.state/'author-assessments'/f'{PR}-{HEAD}.json'

    def run_cli(self):
        return subprocess.run([sys.executable,'-B',str(ROOT/'sup/merge_author.py'),'--author-only','--state',str(self.state),
            '--pr',str(PR),'--head',HEAD], cwd=ROOT, env=self.env, text=True, capture_output=True)

    def create(self):
        result=self.run_cli()
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(self.path.read_text())

    def refuse(self, raw, fragment):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.path.write_bytes(raw if isinstance(raw,bytes) else raw.encode())
        before=self.path.read_bytes()
        result=self.run_cli()
        self.assertNotEqual(result.returncode,0)
        self.assertIn(fragment,result.stderr)
        self.assertEqual(self.path.read_bytes(),before)

    def test_canonical_acceptance_missing_entry_creation_and_symlink_refusal(self):
        canonical=self.create()
        self.assertEqual(set(canonical),{'complete','head','authored_by','assessment_text','source'})
        (self.path).unlink()
        self.assertEqual(self.create(),canonical)
        self.path.unlink()
        target=self.root/'target.json'; target.write_text('{}')
        self.path.symlink_to(target)
        result=self.run_cli()
        self.assertNotEqual(result.returncode,0)
        self.assertIn('symlinked author assessment',result.stderr)

    def test_duplicate_outer_and_nested_source_keys_refuse(self):
        canonical=self.create(); outer=json.dumps(canonical)
        # The final duplicate has the canonical value, as plain json.loads would accept.
        raw=outer[:-1]+',"complete":true}'
        self.refuse(raw,'retained author assessment: duplicate JSON key')
        self.path.unlink(); canonical=self.create()
        nested=json.dumps(canonical)
        nested=nested.replace('"comment_id": 11', '"comment_id": 10, "comment_id": 11')
        self.refuse(nested,'retained author assessment: duplicate JSON key')

    def test_unexpected_assessment_and_source_fields_refuse(self):
        canonical=self.create(); canonical['source']['comment_id']=99
        canonical['extra']='unexpected'
        self.refuse(json.dumps(canonical),'retained author assessment: invalid fields')
        self.path.unlink(); canonical=self.create(); canonical['source']['extra']='unexpected'
        canonical['source']['comment_id']=99
        self.refuse(json.dumps(canonical),'retained author assessment: invalid source reference')

    def test_mismatched_head_refuses(self):
        canonical=self.create(); canonical['head']='b'*40; canonical['source']['comment_id']=99
        self.refuse(json.dumps(canonical),'retained author assessment: head mismatch')

    def test_mismatched_pr_refuses(self):
        canonical=self.create(); canonical['source']['published_url']=canonical['source']['published_url'].replace('/issues/7#','/issues/8#')
        canonical['source']['comment_id']=99
        self.refuse(json.dumps(canonical),'retained author assessment: source PR mismatch')

    def test_malformed_source_fields_refuse(self):
        canonical=self.create(); canonical['source']['published_sha256']='not-a-digest'; canonical['source']['comment_id']=99
        self.refuse(json.dumps(canonical),'retained author assessment: invalid source reference')

    def test_refusal_preserves_invalid_retained_bytes(self):
        self.create()
        self.refuse(b'{broken json','retained author assessment')

    def test_same_pr_head_new_comment_id_refreshes(self):
        canonical=self.create(); canonical['source']['comment_id']=99
        canonical['source']['published_url']=canonical['source']['published_url'].rsplit('-',1)[0]+'-99'
        self.path.write_text(json.dumps(canonical))
        result=self.run_cli()
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(self.path.read_text())['source']['comment_id'],11)


if __name__ == '__main__':
    unittest.main()
