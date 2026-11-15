"""Real bootstrap + run-landed mounts; no live state, network, models or probes.

Synthetic qualification receipts and fixed private GET responses are fixture
inputs. Source/alias/Owner/Git/lease validators and the launcher stay real.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch

SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP));sys.path.insert(0,str(SUP/'tests'))
from sup.tests import test_landing as fixture
from sup.tests import systemd_landing_smoke as smoke
from plan_owner import CHAIN
from health_parts import merge_probe_context as observer


ENTRY='''import json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import merge_record
from health_parts import merge_probe_context as observer,merge_probe_task as tasks
calls=[]
def read(path):
 calls.append(path)
 if path=='pulls/7':return dict(number=7,state='open',head={'sha':'a'*40},base={'ref':'main'})
 if path=='branches/main':return {'commit':{'sha':'b'*40}}
 raise AssertionError(path)
merge_record.api=read
context=tasks.entry_context();deployment=Path(os.environ['AP3_DEPLOYMENT'])
generation=observer.verified_landing(deployment,os.environ['CANDIDATE_SHA'])
receipt=json.loads(observer.regular(deployment/'receipts'/(generation.name+'.json')))
assert receipt['companion_aliases']
for name,path in receipt['companion_aliases'].items():
 alias=Path(path);target=generation/'codex-tasks'/name
 assert alias.resolve()!=target, (alias.resolve(),target)
 assert os.path.samefile(alias,target)
mode=sys.argv[1]
if mode=='good':
 before=observer.observe_source(context)
 with tasks.publish_task() as task:
  assert task.consume() is task
  assert task.check()==before
 print('PASS pinned task aliases')
else:
 if mode=='bad-alias':
  alias=Path(receipt['companion_aliases']['devtools'])
  alias.unlink();alias.symlink_to(alias.parent/'conductor')
 elif mode=='nonlink-alias':
  alias=Path(receipt['companion_aliases']['devtools'])
  alias.unlink();alias.mkdir()
 elif mode=='wrong-source':
  os.environ['CANDIDATE_SHA']='f'*40;context.tooling_commit='f'*40
 else:raise AssertionError(mode)
 for check in (tasks.entry_context,lambda:observer.observe_source(context)):
  try:check()
  except (OSError,ValueError):pass
  else:raise AssertionError('invalid alias/source accepted: '+mode)
 assert not calls,calls
 print('PASS pinned refusal '+mode)
'''


class PinnedTaskLanding(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit

    def prepare(self):
        # First use the real production bootstrap exchange, including all three
        # companion aliases and retained runtime/lock custody.
        _,self.live,self.tools=smoke.prepare_fixture(self)
        pilot=self.stage/'baloot-autopilot3'
        shutil.copytree(SUP,pilot/'sup',dirs_exist_ok=True)
        (pilot/'sup/task_alias_fixture.py').write_text(ENTRY)
        captured=SUP/'tests/fixtures/enforce5'
        for name in ('claude-ledger.md','owner-answers.chain.tsv'):
            shutil.copy2(captured/name,self.tools/name)
        CHAIN.record_checkpoint(self.tools/'owner-answers.chain.tsv.checkpoint.json',
            CHAIN.decode((self.tools/'owner-answers.chain.tsv').read_text())[-1][3],
            'fixture:independent-supervisor-echo')
        (self.tree/'source.py').write_text('new explicit tooling source\n');self.commit()
        self.head=self.git('rev-parse','HEAD')
        self.identity=fixture.land.activate(self.stage,fixture.receipt(self.stage),self.deployment,
            self.tree,self.base,self.head,sync_queue=self.sync)
        self.env=dict(os.environ,TRUSTED_PR_BASE=self.base,CANDIDATE_SHA=self.head,
            PILOT_SIZE_GIT_ROOT=str(self.tree),MERGE_PROBE_PR='7',MERGE_PROBE_REPO=str(self.tree))
        for key in ('PYTHONPATH','PYTHONHOME','GIT_DIR','GIT_WORK_TREE','AP3_DEPLOYMENT','AP3_LANDED_GENERATION'):
            self.env.pop(key,None)

    def launch(self,mode):
        return subprocess.run([sys.executable,'-B',str(self.live/'sup/run-landed.py'),
            '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
            '--live',str(self.live),'sup/task_alias_fixture.py',mode],
            env=self.env,capture_output=True,text=True,timeout=90)

    def test_real_bootstrapped_pinned_namespace_accepts_same_mounted_companions(self):
        self.prepare();result=self.launch('good')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS pinned task aliases',result.stdout)
        self.assertEqual(json.loads((self.deployment/'runtime/baloot-state/.merge-probe-task.lock').read_bytes())['phase'],'revoked')

    def test_pinned_wrong_or_non_symlink_alias_refuses_before_external_reads(self):
        self.prepare();alias=self.tools/'devtools';target=alias.readlink()
        for mode in ('bad-alias','nonlink-alias'):
            try:
                result=self.launch(mode)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertIn('PASS pinned refusal '+mode,result.stdout)
            finally:
                if alias.is_symlink():alias.unlink()
                elif alias.exists():alias.rmdir()
                alias.symlink_to(target)

    def test_pinned_tooling_mismatch_keeps_full_source_refusal(self):
        self.prepare();result=self.launch('wrong-source')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS pinned refusal wrong-source',result.stdout)

    def test_receipt_and_pointer_races_after_real_full_verification_refuse(self):
        self.prepare();original=fixture.land.verify_active
        receipt=self.deployment/'receipts'/(self.identity+'.json');raw=receipt.read_bytes()
        current=self.deployment/'current';target=current.readlink()
        alternate=self.deployment/'generations/other';alternate.mkdir()
        for change in ('aliases','pointer'):
            def verify(*args,**kwargs):
                generation=original(*args,**kwargs)
                if change=='aliases':
                    value=json.loads(raw);value['companion_aliases']={}
                    receipt.write_text(json.dumps(value))
                else:
                    current.unlink();current.symlink_to(alternate)
                return generation
            try:
                with self.subTest(change=change),patch.object(fixture.land,'verify_active',side_effect=verify) as checked:
                    with self.assertRaisesRegex(ValueError,'changed across full verification'):
                        observer.verified_landing(self.deployment,self.head)
                    self.assertEqual(checked.call_count,1)
            finally:
                receipt.write_bytes(raw);current.unlink();current.symlink_to(target)


if __name__=='__main__':unittest.main()
