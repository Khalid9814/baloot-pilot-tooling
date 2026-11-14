"""Reference inventory uses the canonical packet reader and an actual Git tree."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1]


class Census(unittest.TestCase):
    def test_g079_root_files_and_all_reference_consumers_reach_review(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);repo=root/'repo';repo.mkdir();pilot=root/'pilot';(pilot/'sup').mkdir(parents=True);(pilot/'rules').mkdir()
            (pilot/'rules/library-docs.md').write_text('fixture')
            (pilot/'sup/packet-hash.sh').write_bytes((SUP/'packet-hash.sh').read_bytes())
            # Real helper imports are read-only, fixture symlinks never reach live pilot.
            for path in SUP.rglob('*.py'):
                relative=path.relative_to(SUP)
                if 'tests' in relative.parts or '__pycache__' in relative.parts:continue
                target=pilot/'sup'/relative;target.parent.mkdir(parents=True,exist_ok=True)
                target.symlink_to(path)
            (pilot/'sup/isolate.py').unlink()
            (pilot/'sup/isolate.py').write_text('''import os,sys
from pathlib import Path
Path(os.environ['PROMPT']).write_text(sys.stdin.read())
Path(sys.argv[sys.argv.index('-o')+1]).write_text('{"version":2,"complete":true,"blockers":[],"findings":[],"notes":["all references checked"]}')
''')
            def git(*args):return subprocess.run(['git','-C',str(repo),*args],check=True,capture_output=True)
            git('init','-q');(repo/'package.json').write_text('{}');(repo/'scripts').mkdir();(repo/'AGENTS.md').write_text('package.json consumer\n')
            for n in range(31):(repo/'scripts'/f'consumer-{n:02}.test.js').write_text('package.json\n')
            git('add','.');git('-c','user.name=test','-c','user.email=t@example.test','commit','-qm','fixture');git('update-ref','refs/remotes/origin/main','HEAD')
            binary=root/'bin';binary.mkdir()
            gh=binary/'gh';gh.write_text('#!/bin/sh\nexit 0\n');gh.chmod(0o755)
            # Fetch is external; worktree construction and grep use real Git.
            gs=binary/'git';gs.write_text('#!/bin/bash\n[[ "$*" == *" fetch "* ]] && exit 0\nexec /usr/bin/git "$@"\n');gs.chmod(0o755)
            packet=root/'packet';packet.write_text('# PRIORITY TASK\nEXPECTED_FILES: ["package.json"]\n')
            env=dict(os.environ,PILOT_ROOT=str(pilot),PILOT_REPO=str(repo),BALOOT_STATE=str(pilot/'baloot-state'),PATH=str(binary)+':'+os.environ['PATH'],PROMPT=str(root/'prompt'))
            p=subprocess.run(['bash',str(SUP/'packet-dryrun.sh'),str(packet)],env=env,text=True,capture_output=True,timeout=10)
            self.assertEqual(p.returncode,0,p.stderr+p.stdout)
            prompt=(root/'prompt').read_text()
            for n in range(31):self.assertIn(f'- package.json <- scripts/consumer-{n:02}.test.js',prompt)
            self.assertIn('- package.json <- AGENTS.md',prompt)
            self.assertNotIn('CENSUS_INCOMPLETE',prompt)
            # Invalid scope remains explicitly unassessed; it cannot masquerade
            # as an exhaustive empty reference list in the review prompt.
            packet.write_text('# PRIORITY TASK\nEXPECTED_FILES: ["../escape"]\n')
            p=subprocess.run(['bash',str(SUP/'packet-dryrun.sh'),str(packet)],env=env,text=True,capture_output=True,timeout=10)
            self.assertIn('CENSUS_INCOMPLETE',(root/'prompt').read_text())
