"""Private landed producer/transport/Owner/store journey, with real verifiers."""
import shutil
from sup.tests import test_merge_bound_probe as original


ENTRY='''import json,sys,time
from pathlib import Path
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from health_parts import merge_probe_task as tasks,merge_probe_run as runner
from health_parts import merge_probe_receipt as receipts,merge_probe_get as broker
from health_parts import merge_rollout_runtime as runtime,merge_rollout_contract as contract
from health_parts import merge_rollout_store as store,merge_probe_repository as repository
from plan_owner import CHAIN
from owner_record import record
import os
broker.REAL_GH=os.environ['FIXTURE_GH']
mode=sys.argv[1]
context=tasks.entry_context()
ledger=context.tasks/'claude-ledger.md';chain=context.tasks/'owner-answers.chain.tsv'
seed=context.tasks/'rollout-fixture-plan.json'
seed.write_bytes(contract.encoded(CHAIN.seed_plan(chain.read_text())))
with tasks.publish_task() as task:
 if len(sys.argv)>2:
  if not contract.hex_value(sys.argv[2],64):raise ValueError('exact original fixture probe nonce required')
  directory=context.state/'.merge-probe-runs'/sys.argv[2]
 else:directory=runner.run(task)
 historical=receipts.read_observation(task,directory.name)
 assert historical['observation']['status']=='completed'
 assert not historical['activation_authorized']
 if mode=='seed':
  before=len(list((context.state/'.merge-probe-runs').iterdir()))
  try:runner.run(task)
  except (ValueError,OSError):pass
  else:raise AssertionError('consumed Task launched another probe')
  assert len(list((context.state/'.merge-probe-runs').iterdir()))==before
if mode=='seed':
 print(json.dumps(dict(status='completed',directory=str(directory),mode=mode)))
 raise SystemExit(0)
old_task=task
archive=context.state/'.merge-probe-runs'
count=lambda:len(list(archive.iterdir()))
first_count=count()
try:runner.run(old_task)
except (ValueError,OSError):pass
else:raise AssertionError('revoked Task launched another probe')
assert count()==first_count
if mode=='delayed-owner':
 # Advance wall time consistently at the Task/receipt/runtime boundaries.
 # Monotonic deadlines and the 300-second lifetime remain unchanged.
 real_time=time.time
 clock=SimpleNamespace(time=lambda:real_time()+360,sleep=time.sleep,monotonic=time.monotonic)
 for module in (tasks,runner,receipts,runtime,repository):module.time=clock
now=runtime.time.time()
stamp=lambda value:datetime.fromtimestamp(value,timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
observed=runtime.observe()
value=contract.proposal(dict(schema=1,purpose='activate',binding=observed.value['binding'],
 owner_anchor=observed.value['owner_checkpoint'],issued_at=stamp(now-5),expires_at=stamp(now+600),
 nonce='f'*64,probe_sha256=historical['receipt_sha256']))
raw=contract.encoded(value)
approval=record(ledger,chain,seed,contract.SUBJECT,contract.question(raw),'اعتمد',timestamp=stamp(now-2))
rows=CHAIN.inventory(ledger.read_text(),CHAIN.seed_plan(chain.read_text()))
head=CHAIN.verify(chain.read_text(),rows)
CHAIN.record_checkpoint(context.owner_checkpoint,head,'fixture:independent-owner-echo')
owner_receipt=dict(evidence_url=approval['reference'],evidence_sha256=contract.digest(approval['block'].encode()))
race_modes=('activation-owner-race','activation-head-race','activation-expiry-race')
activation_refused=False;interruption_held=False
if mode in race_modes:
 original_run=runner.run;race={}
 def changed_after_real_verification(task):
  completed=original_run(task)
  proof=json.loads((completed/'receipt.json').read_bytes())
  assert proof['status']=='completed','fault must follow actual full verification'
  race['directory']=completed
  if mode=='activation-owner-race':
   record(ledger,chain,seed,contract.SUBJECT,contract.question(raw),'لا',timestamp=stamp(now-1))
   current=CHAIN.verify(chain.read_text(),CHAIN.inventory(ledger.read_text(),CHAIN.seed_plan(chain.read_text())))
   CHAIN.record_checkpoint(context.owner_checkpoint,current,'fixture:late-current-owner-refusal')
  elif mode=='activation-head-race':
   path=Path(os.environ['FIXTURE_DATA']);race['external_before']=path.read_bytes()
   changed=json.loads(race['external_before']);changed['pr']['head']['sha']='0'*40
   path.write_text(json.dumps(changed))
  else:runtime.time=SimpleNamespace(time=lambda:now+601,monotonic=time.monotonic)
  return completed
 runner.run=changed_after_real_verification
 try:
  try:runtime.activate(raw,owner_receipt,directory.name)
  except ValueError:activation_refused=True
  else:raise AssertionError('late current authority drift published activation')
 finally:
  runner.run=original_run
  if 'external_before' in race:Path(os.environ['FIXTURE_DATA']).write_bytes(race['external_before'])
 assert activation_refused and count()==first_count+1
 assert store.current(context.state)==(None,None)
 assert not (context.state/'merge-record-activated').exists()
 assert any(e['kind']=='completion' and e.get('accepted') is True
            for e in json.loads((race['directory']/'execution.json').read_bytes())['events'])
elif mode=='interrupted-activation-pointer':
 atomic=store.atomic
 def interrupted(path,data):
  if Path(path).name=='current.json':raise OSError('fixture interrupted activation selection')
  return atomic(path,data)
 with patch.object(store,'atomic',side_effect=interrupted):
  try:runtime.activate(raw,owner_receipt,directory.name)
  except OSError:interruption_held=True
  else:raise AssertionError('publication interruption disappeared')
 assert interruption_held and store.current(context.state)==(None,None)
 assert (context.state/'merge-record-activated').exists()
 assert (context.state/'enforce-merge-record').read_bytes()==b'enforce\\n'
 from health_parts.merge_mode import effective_enforcement_mode,health_alert
 assert effective_enforcement_mode(context.state,repo=context.product_repo,pr=context.pr)['required']
 identity=runtime.activate(raw,owner_receipt,directory.name)
 assert store.current(context.state)[1]['purpose']=='activate'
 assert count()==first_count+2,'interrupted selection requires new full current verification'
 assert runtime.activate(raw,owner_receipt,directory.name)==identity
 assert count()==first_count+2,'known replay must not launch again'
 policy=effective_enforcement_mode(context.state,repo=context.product_repo,pr=context.pr)
 assert policy['required'] and health_alert(policy) is None
elif mode=='expired-proposal':
 runtime.time=SimpleNamespace(time=lambda:now+601,monotonic=time.monotonic)
 before=count()
 try:runtime.activate(raw,owner_receipt,directory.name)
 except ValueError:pass
 else:raise AssertionError('expired declaration activated')
 assert count()==before and store.current(context.state)==(None,None)
 assert not (context.state/'merge-record-activated').exists()
else:
 identity=runtime.activate(raw,owner_receipt,directory.name)
 _,installed=store.current(context.state)
 assert installed['purpose']=='activate'
 assert installed['probe']==dict(nonce=directory.name,sha256=historical['receipt_sha256'])
 assert count()==first_count+1,'activation must run full current verification exactly once'
 validation=archive/installed['revalidation']['nonce']
 events=json.loads((validation/'execution.json').read_bytes())['events']
 assert any(e['kind']=='completion' and e.get('accepted') is True for e in events)
 assert any(e['kind']=='merge-entry' and e['rc']==0 and '--require-completion' in e['args'] for e in events)
 before={str(p):p.read_bytes() for p in store.directory(context.state).iterdir() if p.is_file()}
 assert runtime.activate(raw,owner_receipt,directory.name)==identity
 assert count()==first_count+1,'known activation replay must not launch another probe'
 assert {str(p):p.read_bytes() for p in store.directory(context.state).iterdir() if p.is_file()}==before
 from health_parts.merge_mode import effective_enforcement_mode,health_alert
 policy=effective_enforcement_mode(context.state,repo=context.product_repo,pr=context.pr)
 assert policy['required'] and not policy['refused'] and health_alert(policy) is None
 # Changing a current input prevents replay from borrowing the old full proof.
 changed=context.state/'new-current-proof-input';changed.write_bytes(b'new current authority input')
 try:runtime.activate(raw,owner_receipt,directory.name)
 except ValueError:pass
 else:raise AssertionError('changed current inputs reused stale completion')
 assert count()==first_count+1
 assert {str(p):p.read_bytes() for p in store.directory(context.state).iterdir() if p.is_file()}==before
 changed.unlink()
 if mode=='stage-after-activation':
  observed=runtime.observe()
  staged=contract.encoded(contract.proposal(dict(schema=1,purpose='staged',binding=observed.value['binding'],
   owner_anchor=observed.value['owner_checkpoint'],issued_at=stamp(now-5),expires_at=stamp(now+600),
   nonce='e'*64,probe_sha256=None)))
  assent=record(ledger,chain,seed,contract.SUBJECT,contract.question(staged),'اعتمد',timestamp=stamp(now-1))
  latest=CHAIN.verify(chain.read_text(),CHAIN.inventory(ledger.read_text(),CHAIN.seed_plan(chain.read_text())))
  CHAIN.record_checkpoint(context.owner_checkpoint,latest,'fixture:explicit-new-stage-request')
  receipt=dict(evidence_url=assent['reference'],evidence_sha256=contract.digest(assent['block'].encode()))
  try:runtime.install_stage(staged,receipt)
  except ValueError:pass
  else:raise AssertionError('new staging silently downgraded prior activation')
  assert store.current(context.state)[1]['purpose']=='activate'
  assert effective_enforcement_mode(context.state,repo=context.product_repo,pr=context.pr)['required']
  assert {str(p):p.read_bytes() for p in store.directory(context.state).iterdir() if p.is_file()}==before
 refusal=record(ledger,chain,seed,contract.SUBJECT,contract.question(raw),'لا',timestamp=stamp(now-1))
 head=CHAIN.verify(chain.read_text(),CHAIN.inventory(ledger.read_text(),CHAIN.seed_plan(chain.read_text())))
 CHAIN.record_checkpoint(context.owner_checkpoint,head,'fixture:independent-owner-refusal')
 try:runtime.activate(raw,owner_receipt,directory.name)
 except ValueError:pass
 else:raise AssertionError('superseded Owner approval activated')
 assert count()==first_count+1
 assert (context.state/'enforce-merge-record').read_bytes()==b'enforce\\n'
 assert effective_enforcement_mode(context.state,repo=context.product_repo,pr=context.pr)['required']
print(json.dumps(dict(status='completed',directory=str(directory),mode=mode,probe_count=count(),
 activation_refused=activation_refused,interruption_held=interruption_held)))
'''


class Fixture:
    def __init__(self):
        self.base=original.BoundProbe()
        self.base.entry_source=ENTRY
        try:self.base.setUp()
        except BaseException:
            self.base.doCleanups();raise
        self.unconfirmed=False

    def initialize_shared(self):
        """One genuine historical observation, never a cached current verdict.

        Each activation still obtains its own Task and executes full current
        Completion. Fresh Tasks validate this original protected receipt through
        the real reader. The eight cases reset only private input preconditions;
        the original state-directory inode, Git graph and sealed code stay put.
        """
        value,directory=self.base.invoke('seed')
        if value['status']!='completed':raise AssertionError('real shared fixture observation refused')
        self.baseline=self.base.root/'activation-baseline';self.baseline.mkdir()
        for name,path in (('state',self.base.state),('tasks',self.base.tasks)):
            shutil.copytree(path,self.baseline/name,symlinks=True)
        shutil.copy2(self.base.root/'data.json',self.baseline/'data.json')
        self.base.fixture_args=(directory.name,)

    def reset(self):
        if self.unconfirmed:raise AssertionError('previous fixture process outcome unconfirmed; cannot reuse inputs')
        for name,path in (('state',self.base.state),('tasks',self.base.tasks)):
            for member in path.iterdir():
                if member.is_symlink() or not member.is_dir():member.unlink()
                else:shutil.rmtree(member)
            for member in (self.baseline/name).iterdir():
                if member.is_symlink():(path/member.name).symlink_to(member.readlink(),target_is_directory=member.is_dir())
                elif member.is_dir():shutil.copytree(member,path/member.name,symlinks=True)
                else:shutil.copy2(member,path/member.name)
        shutil.copy2(self.baseline/'data.json',self.base.root/'data.json')

    def close(self):self.base.doCleanups()

    def invoke(self,mode):
        try:return self.base.invoke(mode)
        except BaseException:
            self.unconfirmed=True;raise
