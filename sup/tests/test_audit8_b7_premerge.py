"""Real isolated Git merge/conflict regression fixtures for batch 7."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]
TRAILERS='Co-Authored-By: Codex <noreply@openai.com>\nAuthored-by-agent: Codex'

class Premerge(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='b7-merge-');self.addCleanup(self.temp.cleanup)
        self.repo=Path(self.temp.name)
        self.env=dict(os.environ,INTEGRATION_SCOPE='["real.txt","apps/mobile/lib/protocol/game_protocol_contract.g.dart"]',GIT_AUTHOR_NAME='fixture',GIT_AUTHOR_EMAIL='fixture@test',GIT_COMMITTER_NAME='fixture',GIT_COMMITTER_EMAIL='fixture@test')
        self.git('init','-q');self.git('config','core.hooksPath','/dev/null')
    def git(self,*args):return subprocess.run(['git',*args],cwd=self.repo,env=self.env,text=True,capture_output=True,check=True).stdout.strip()
    def write(self,path,text):
        f=self.repo/path;f.parent.mkdir(parents=True,exist_ok=True);f.write_text(text)
    def commit(self,msg):self.git('add','.');self.git('commit','-qm',msg);return self.git('rev-parse','HEAD')
    def conflict(self,path):
        self.write(path,'base\n');self.commit('base');self.git('branch','topic')
        self.write(path,'main\n');self.commit('main');self.git('update-ref','refs/remotes/origin/main','HEAD')
        self.git('checkout','-q','topic');self.write(path,'topic\n');self.commit('topic')
    def shell(self,body):return subprocess.run(['bash','-c','source "$1"\n'+body,'bash',str(ROOT/'premerge.sh')],cwd=self.repo,env=self.env,text=True,capture_output=True,timeout=30)
    def test_F024_unpark_emits_required_trailers_without_hooks(self):
        self.conflict('real.txt')
        r=self.shell("premerge_park || exit $?\nprintf 'resolved\\n' > real.txt\nunpark topic")
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual(len(self.git('rev-list','--parents','-n','1','HEAD').split()),3)
        self.assertTrue(self.git('show','-s','--format=%B','HEAD').endswith('\n\n'+TRAILERS))
    def test_F026_dart_only_conflict_is_regenerated(self):
        dart='apps/mobile/lib/protocol/game_protocol_contract.g.dart'
        self.conflict(dart)
        # Stub only the repo's generator invocation; execute the real premerge code.
        r=self.shell('''regen_generated() { printf 'regenerated\\n' > apps/mobile/lib/protocol/game_protocol_contract.g.dart; git add -- apps/mobile/lib/protocol/game_protocol_contract.g.dart; }
premerge_main''')
        self.assertEqual(r.returncode,0,r.stderr)
        self.assertEqual((self.repo/dart).read_text(),'regenerated\n')
