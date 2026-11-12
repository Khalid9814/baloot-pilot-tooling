"""Actual conflict recovery uses one generator invocation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[2]


class GeneratedMerge(unittest.TestCase):
    def test_G175_generated_conflict_runs_generator_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'repo';root.mkdir()
            env=dict(os.environ,GIT_AUTHOR_NAME='test',GIT_AUTHOR_EMAIL='t@t',
                     GIT_COMMITTER_NAME='test',GIT_COMMITTER_EMAIL='t@t')
            def git(*args):
                return subprocess.run(['git',*args],cwd=root,env=env,check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q','-b','main');f=root/'packages/game-protocol/generated/out.json';f.parent.mkdir(parents=True)
            f.write_text('base\n');git('add','.');git('commit','-qm','base')
            git('checkout','-qb','work');f.write_text('work\n');git('commit','-qam','work')
            git('checkout','-q','main');f.write_text('main\n');git('commit','-qam','main');git('update-ref','refs/remotes/origin/main','HEAD')
            git('checkout','-q','work')
            shell='''source "$1/premerge.sh"
INTEGRATION_SCOPE='["packages/game-protocol/generated/out.json"]'
COUNT="$2/count"
regen_generated() { echo invoked >> "$COUNT"; echo generated > packages/game-protocol/generated/out.json; git add -- packages/game-protocol/generated/out.json; }
premerge_main
'''
            result=subprocess.run(['bash','-c',shell,'_',str(ROOT),tmp],cwd=root,env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual((Path(tmp)/'count').read_text().count('invoked'),1)
            self.assertEqual(git('status','--porcelain','--untracked-files=no'),'')
