"""Hosted real unrelated-controller observation is read-only, never Task GO."""
import copy
import json
import os
import select
import subprocess
import sys
import unittest
from sup.tests import test_task_close_producer_binding as fixtures

ACTOR='''import fcntl,json,os,sys
from pathlib import Path
import psutil
sys.path.insert(0,sys.argv[1]+'/sup')
from task_close import producer_binding
fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY)
fcntl.flock(fd,fcntl.LOCK_SH);os.environ['TASK_PRODUCER_SOURCE_FD']=str(fd)
who=dict(pid=os.getpid(),boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip(),created=psutil.Process().create_time())
print(json.dumps(producer_binding.capture(who)),flush=True)
if sys.stdin.readline().strip()=='unlock':
 fcntl.flock(fd,fcntl.LOCK_UN);print('unlocked',flush=True);sys.stdin.read()
'''
OBSERVER='''import json,sys
sys.path.insert(0,sys.argv[1]+'/sup')
from task_close import producer_binding
value=json.loads(sys.argv[2])
try:
 result=(producer_binding.capture(value['actor']) if sys.argv[3]=='go' else producer_binding.observe_idle(value))
 print(json.dumps(dict(accepted=True,value=result)))
except producer_binding.Held as error:print(json.dumps(dict(accepted=False,error=str(error))))
'''


class IdleControllerObservation(unittest.TestCase):
    def setUp(self):fixtures.ProducerBindingTests.setUp(self)

    def start_controller(self):
        child=subprocess.Popen([sys.executable,'-B','-c',ACTOR,str(self.pilot)],
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        def stop():
            if child.poll() is None:child.stdin.close()
            try:child.wait(timeout=10)
            except subprocess.TimeoutExpired:child.kill();child.wait(timeout=10)
            child.stdout.close();child.stderr.close()
        self.addCleanup(stop)
        self.assertTrue(select.select([child.stdout],[],[],40)[0],'actual controller did not publish its observation')
        return child,json.loads(child.stdout.readline())

    def observe(self,value,mode='idle'):
        result=subprocess.run([sys.executable,'-B','-c',OBSERVER,str(self.pilot),json.dumps(value),mode],
            env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'),capture_output=True,text=True,check=True,timeout=45)
        return json.loads(result.stdout)

    def test_actual_unrelated_idle_controller_can_be_observed_but_cannot_grant_new_go(self):
        _,binding=self.start_controller()
        result=self.observe(binding)
        self.assertTrue(result['accepted'],result)
        self.assertEqual(result['value'],{k:binding['actor'][k] for k in ('pid','boot','created')})
        rejected=self.observe(binding,'go')
        self.assertFalse(rejected['accepted'])
        self.assertIn('actual invoking ancestor',rejected['error'])
        changed=copy.deepcopy(binding);changed['admitted']=True
        self.assertFalse(self.observe(changed)['accepted'])

    def test_actual_idle_controller_unlock_revokes_the_exemption_even_if_another_holder_remains(self):
        child,binding=self.start_controller()
        child.stdin.write('unlock\n');child.stdin.flush()
        self.assertTrue(select.select([child.stdout],[],[],10)[0])
        self.assertEqual(child.stdout.readline().strip(),'unlocked')
        result=self.observe(binding)
        self.assertFalse(result['accepted'])
        self.assertIn('shared flock',result['error'])
