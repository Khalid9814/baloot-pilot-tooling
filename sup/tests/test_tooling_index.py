import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('index',Path(__file__).parents[1]/'tooling-index.py')
INDEX=importlib.util.module_from_spec(spec);spec.loader.exec_module(INDEX)
class ToolingIndexTests(unittest.TestCase):
    def test_prose_and_patterns_are_sources(self):
        for data in ['token password BEGIN sk- ghp_', 'def token(): pass', '-----BEGIN PRIVATE KEY-----', INDEX.Path(INDEX.__file__).read_text()]:
            self.assertIsNone(INDEX.secret_reason(data.encode()))
    def test_real_formats_refuse(self):
        for value in ['ghp_'+'a'*36, 'github_pat_'+'a'*82, 'sk-proj-'+'a'*60,
                      'AKIA'+'A'*16, '-----BEGIN '+'OPENSSH PRIVATE KEY-----\n'+'A'*64+'\n-----END OPENSSH PRIVATE KEY-----',
                      'eyJ'+'a'*12+'.'+'b'*20+'.'+'c'*32]:
            self.assertIsNotNone(INDEX.secret_reason(value.encode()))
    def test_invalid_encoding_refuses(self):
        with self.assertRaises(UnicodeError): INDEX.secret_reason(bytes([255]))

class SnapshotTests(unittest.TestCase):
    def test_history_survives_keywords_and_secret_refusal(self):
        import tempfile, subprocess, json, contextlib, io
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp);root=base/'pilot';root.mkdir();(root/'sup').mkdir();gd=base/'tooling.git'
            def git(*args):
                return subprocess.run(['git','--git-dir='+str(gd),'--work-tree='+str(root),*args],check=True,capture_output=True,text=True).stdout.strip()
            subprocess.run(['git','init','--bare','-q',str(gd)],check=True)
            git('config','user.name','fixture');git('config','user.email','fixture@local');git('config','commit.gpgsign','false')
            policy=dict(directories=['.'],prune=['runtime','__pycache__'],deny=['*.bak*','*token*'],allow=['*.py','*.sh','sup/**'])
            (gd/'tooling-policy.json').write_text(json.dumps(policy))
            (gd/'info/exclude').write_text('*.py\n*.sh\n')
            source=root/'plan-next.py';source.write_text('# token password BEGIN\n')
            (root/'token-helper.py').write_text('pass\n');(root/'backup.sh.bak').write_text('old')
            with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                head=INDEX.snapshot(root,gd,'P2-1 fixture')
                source.write_text('# token and BEGIN still tracked\n')
                next_head=INDEX.snapshot(root,gd,'P2-1 keyword change')
            self.assertNotEqual(head,next_head)
            self.assertIn('token-helper.py',git('ls-files').splitlines())
            self.assertIn('still tracked',git('show','HEAD:plan-next.py'))
            record=json.loads(git('show','HEAD:sup/tooling-exclusions.json'))
            self.assertEqual(record['excluded_files'],[dict(path='backup.sh.bak',reason='runtime/backup or sensitive file rule: *.bak*')])
            source.write_text('ghp_'+'a'*36)
            with self.assertRaisesRegex(ValueError,'refused entire commit'):INDEX.snapshot(root,gd,'must not commit')
            self.assertEqual(git('rev-parse','HEAD'),next_head)
            self.assertIn('plan-next.py',git('ls-files').splitlines())
