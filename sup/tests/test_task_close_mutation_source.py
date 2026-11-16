"""Hosted real producer/profile/mutation boundaries on complete private source.

Only an unrelated private source member changes between reserve and mutation.
No actor, profile/verifier outcome, packet stamp or publication record is faked.
These narrow source checks do not qualify remote GO or terminal acceptance.
"""
import json
import os
import subprocess
import sys
import unittest
from sup.tests import test_task_close_producer_binding as fixtures

SCRIPT='''import fcntl,json,os,sys
from pathlib import Path
sys.dont_write_bytecode=True
pilot=Path(sys.argv[1]);mode=sys.argv[2]
sys.path.insert(0,str(pilot/'sup'))
from task_custody import reserve_task,update,_reserve
from task_close import records,projections,custody,source_profile,source_profiles,producer_binding
state=pilot.parent/'mutation-state';state.mkdir()
fd=os.open(pilot,os.O_RDONLY|os.O_DIRECTORY);fcntl.flock(fd,fcntl.LOCK_SH)
os.environ.update(BALOOT2_SHADOW='0',TASK_PRODUCER_SOURCE_FD=str(fd))
if mode=='reserve-foreign':
 import psutil
 actor=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
 observed=producer_binding.capture(actor);profile=source_profiles.capture(state)
 refused=False
 try:_reserve(state,'TASK_CODE: MUTATION\\n','khalidWorks',actor['pid']+1,
  dict(actor,pid=actor['pid']+1),source_profile=profile,producer_observation=observed)
 except ValueError as error:
  assert 'canonical reserve differs from actual source controller' in str(error)
  refused=True
 assert refused
 assert not (state/'task-leases/MUTATION.json').exists()
 assert not (state/'task-leases/MUTATION.md').exists()
 actual=reserve_task(state,'TASK_CODE: MUTATION\\n','khalidWorks',os.getpid())
 assert actual['source_profile_ref']==profile
 assert actual['producer_binding']==observed
 print(json.dumps(dict(refused=refused,restored_positive=True,profile_reference_unchanged=True)))
 raise SystemExit(0)
row=reserve_task(state,'TASK_CODE: MUTATION\\n','khalidWorks',os.getpid())
context=records.context(row)
projection=state/'claims/slot1';projection.parent.mkdir()
projection.write_text('TASK_CODE: MUTATION\\n'+row['generation']+'\\n')
if mode=='cleanup':
 with records.locked(state):projections.register(state,'MUTATION',row['generation'],['claims/slot1'])
before=(state/'task-leases/MUTATION.json').read_bytes()
packet=(state/'task-leases/MUTATION.md').read_bytes()
image=projection.read_bytes();inode=projection.stat().st_ino
def effect():
 if mode=='update':return update(state,'MUTATION',row['generation'],holder=context,phase='branching')
 if mode=='cleanup':return custody.cleanup(state,'MUTATION',row['generation'],['claims/slot1'],context)
 if mode=='register':
  with records.locked(state):return projections.register(state,'MUTATION',row['generation'],['claims/slot1'])
 raise AssertionError(mode)
member=pilot/'sup/task_close/completion.py';original=member.read_bytes()
member.write_bytes(original+b'\\n# deterministic private source drift after actual reserve\\n')
refused=False
try:effect()
except source_profile.Held:refused=True
assert refused,'changed complete source reached canonical mutation'
assert (state/'task-leases/MUTATION.json').read_bytes()==before
assert (state/'task-leases/MUTATION.md').read_bytes()==packet
assert projection.read_bytes()==image and projection.stat().st_ino==inode
member.write_bytes(original)
effect() # REAL positive with exact original source restored, no new profile.
after=records.task(state,'MUTATION')
if mode=='update':assert after['phase']=='branching'
elif mode=='cleanup':assert not projection.exists()
else:assert after['projections'][0]['path']=='claims/slot1'
assert after['source_profile_ref']==row['source_profile_ref']
print(json.dumps(dict(refused=refused,restored_positive=True,profile_reference_unchanged=True)))
'''


class MutationSourceStamp(unittest.TestCase):
    def setUp(self):fixtures.ProducerBindingTests.setUp(self)

    def invoke(self,mode):
        result=subprocess.run([sys.executable,'-B','-c',SCRIPT,str(self.pilot),mode],
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stderr)
        value=json.loads(result.stdout)
        self.assertTrue(value['refused'])
        self.assertTrue(value['restored_positive'])
        self.assertTrue(value['profile_reference_unchanged'])

    def test_canonical_update_checks_complete_source_before_mutation(self):self.invoke('update')
    def test_projection_registration_checks_complete_source_before_capturing_rights(self):self.invoke('register')
    def test_projection_cleanup_checks_complete_source_before_retiring_inode(self):self.invoke('cleanup')
    def test_actual_source_observation_cannot_be_transferred_to_another_reservation_actor(self):self.invoke('reserve-foreign')


if __name__=='__main__':unittest.main()
