"""B4 P1 regressions. CI: sup/enforcement-selftest.sh unittest discovery."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from merge_producer import BOT, bot_verdict
from plan_evidence import Provider

spec = importlib.util.spec_from_file_location('b4_reap', SUP/'reap.py')
reap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reap)


class ReviewCompletion(unittest.TestCase):
    def test_G020_findings_require_completed_latest_attempt_through_shell(self):
        head = 'a'*40
        with tempfile.TemporaryDirectory() as tmp:
            fixture = Path(tmp)/'comments'
            for status, want in [('in_progress','none'), ('queued','none'), ('completed','findings')]:
                with self.subTest(status=status):
                    c = dict(id=1, user=dict(login=BOT), created_at='2026-11-12T00:00:00Z',
                             body='<!-- codex-review-state:v1 '+json.dumps(dict(code_review=dict(
                                 commit_sha=head, status=status, has_unresolved_findings=True)))+' -->')
                    self.assertEqual(bot_verdict([c], head), want)
                    fixture.write_text(json.dumps([[c]]))
                    r = subprocess.run(['bash','-c',
                        'A="$1"; R=fixture; gh() { cat "$BOT_FIXTURE"; }; source "$A/mergegate.sh"; bot_state 7 "$2"',
                        '_',str(SUP.parent),head], env=dict(os.environ,BOT_FIXTURE=str(fixture)),
                        capture_output=True,text=True,timeout=10)
                    self.assertEqual(r.returncode,0,r.stderr)
                    self.assertEqual(r.stdout.strip(),want)


class EvidenceGit(unittest.TestCase):
    def test_G040_replacement_cannot_supply_ancestry_or_file_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            def git(*args):
                return subprocess.run(['git','-C',tmp,*args],check=True,capture_output=True,text=True).stdout.strip()
            git('init','-q');git('config','user.name','Fixture');git('config','user.email','fixture@example.invalid')
            (root/'proof').write_text('root');git('add','.');git('commit','-qm','root');base=git('rev-parse','HEAD')
            (root/'proof').write_text('main');git('commit','-qam','main');main=git('rev-parse','HEAD')
            git('update-ref','refs/remotes/origin/main',main)
            git('checkout','-q','--detach',base)
            (root/'proof').write_text('side');git('commit','-qam','side');side=git('rev-parse','HEAD')
            provider=Provider.__new__(Provider);provider.repo=root;provider.inputs={}
            self.assertTrue(provider.on_main(base))
            self.assertFalse(provider.on_main(side))
            replacement=git('commit-tree',side+'^{tree}','-p',side,'-m','forged main ancestry')
            git('replace',main,replacement)
            git('merge-base','--is-ancestor',side,'origin/main')  # raw Git is fooled
            self.assertFalse(provider.on_main(side))
            self.assertEqual(provider.git('show',main+':proof').stdout,'main')
            (root/'.git/info/grafts').write_text(main+' '+side+'\n')
            self.assertFalse(provider.on_main(side))
            git('config','alias.evidence','!echo unsafe')
            self.assertNotEqual(provider.git('show',main+':proof').returncode,0)


class ProcessInventory(unittest.TestCase):
    def test_G047_unreadable_live_child_protects_disk_until_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);runs=root/'runs';run=runs/'old';run.mkdir(parents=True)
            (run/'evidence').write_text('retained')
            script='''import ctypes,os,sys
os.chdir(sys.argv[1])
assert ctypes.CDLL(None).prctl(4,0,0,0,0)==0
print('ready',flush=True)
sys.stdin.readline()
'''
            child=subprocess.Popen([sys.executable,'-c',script,str(run)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
            try:
                self.assertEqual(child.stdout.readline().strip(),'ready')
                # Age is injected so the live consumer is the sole protection.
                with patch.object(reap,'A',str(root)), patch.object(reap,'say'), patch.object(reap,'newest_mtime',return_value=1):
                    ps=reap.procs()
                    self.assertIn(child.pid,[p[0] for p in ps])
                    self.assertEqual(reap.disk(False,now=10*reap.DAY,runs=str(runs),repo=str(root/'absent'),ps=ps),([],[]))
                    self.assertTrue(run.exists())
            finally:
                child.communicate('\n',timeout=5)
            with patch.object(reap,'A',str(root)), patch.object(reap,'say'), patch.object(reap,'procs',return_value=[]), patch.object(reap,'newest_mtime',return_value=1):
                removed,_=reap.disk(False,now=10*reap.DAY,runs=str(runs),repo=str(root/'absent'),ps=[])
                self.assertEqual(removed,[str(run)])
                self.assertFalse(run.exists())


class ReviewPolicy(unittest.TestCase):
    def test_G022_database_review_separates_draft_and_merge_evidence(self):
        # This is a prompt contract, not an execution gate or proof of a CI run.
        text=(SUP.parent/'autoreview/cloud/system.md').read_text()
        self.assertIn('Before Ready, review database-lane wiring and static safety',text)
        self.assertIn('After Ready, the merge gate requires actual zero-skipped execution on the exact final head',text)
        self.assertNotIn('0 skipped (prove it from that lane\'s log)',text)


if __name__=='__main__':unittest.main()
