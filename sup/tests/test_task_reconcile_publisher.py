"""Hosted actual creator death cannot reclaim an executing admitted publisher.

The complete public-effect census callback is an explicit no-PR unit input.
All source/Task/GO/run/group/controller-death and drain checks are real. This is
not a GitHub provider/Completion/remote-runtime acceptance claim.
"""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import psutil

ROOT=Path(__file__).resolve().parents[2]
CONTROLLER='''import json,os,unittest
from sup.tests.task_publication_fixture import PublicationFixture
case=unittest.TestCase()
try:
 f=PublicationFixture(case)
 process=f.launch(mode='wait');effect=f.effect()
 print(json.dumps(dict(root=f.temp.name,tree=str(f.tree),state=str(f.state),sup=str(f.sup),
  release=str(f.release),task=f.task['task_code'],creator=f.task['identity'],group=os.getpgrp(),
  coordinator=dict(pid=process.pid,created=__import__('psutil').Process(process.pid).create_time()),
  publisher=dict(pid=effect['pid'],created=effect['created']))),flush=True)
 os._exit(0) # Real creator death; retain original running child/GO, no fake dead flag.
except BaseException:
 case.doCleanups();raise
'''
RECONCILE='''import json,sys
sys.path.insert(0,sys.argv[1])
from task_custody import reconcile
try:print(json.dumps(dict(recovered=reconcile(sys.argv[2],sys.argv[3],lambda row:False))))
except ValueError as error:print(json.dumps(dict(held=True,error=str(error))))
'''


class ReconcilePublisher(unittest.TestCase):
    def alive(self,identity):
        try:
            item=psutil.Process(identity['pid'])
            return item.create_time()==identity['created'] and item.status() not in (psutil.STATUS_ZOMBIE,psutil.STATUS_DEAD)
        except psutil.NoSuchProcess:return False

    def wait(self,predicate):
        end=time.monotonic()+5
        while time.monotonic()<end:
            if predicate():return True
            time.sleep(.02)
        return predicate()

    def cleanup(self,meta):
        for key,group in (('publisher',meta['publisher']['pid']),('coordinator',meta['group'])):
            if self.alive(meta[key]):
                try:
                    if os.getpgid(meta[key]['pid'])==group:os.killpg(group,signal.SIGKILL)
                except ProcessLookupError:pass
        root=Path(meta['root']).resolve()
        if (root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith('tmp') and
                Path(meta['tree'])==root/'pilot'):shutil.rmtree(root)

    def reconcile(self,meta):
        result=subprocess.run([sys.executable,'-B','-c',RECONCILE,meta['sup'],meta['state'],meta['task']],
            env=dict(os.environ,BALOOT2_SHADOW='0',PYTHONDONTWRITEBYTECODE='1'),
            capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stderr)
        return json.loads(result.stdout)

    def test_real_dead_creator_with_live_go_publisher_holds_then_original_completion_recovers_once(self):
        controller=subprocess.run([sys.executable,'-B','-c',CONTROLLER],
            env=dict(os.environ,PYTHONPATH=str(ROOT),PYTHONDONTWRITEBYTECODE='1'),
            start_new_session=True,capture_output=True,text=True,timeout=45)
        self.assertEqual(controller.returncode,0,controller.stderr)
        meta=json.loads(controller.stdout);self.addCleanup(self.cleanup,meta)
        self.assertFalse(self.alive(meta['creator']))
        self.assertTrue(self.alive(meta['publisher']))
        state=Path(meta['state']);lease=state/'task-leases'/ (meta['task']+'.json')
        packet=lease.with_suffix('.md');before=lease.read_bytes();raw=packet.read_bytes()
        held=self.reconcile(meta)
        self.assertTrue(held['held'],held)
        self.assertIn('publisher is live or unknown',held['error'])
        self.assertEqual(lease.read_bytes(),before);self.assertEqual(packet.read_bytes(),raw)
        self.assertFalse((state/'priority-queue').exists())
        Path(meta['release']).touch()
        self.assertTrue(self.wait(lambda:not self.alive(meta['coordinator']) and not self.alive(meta['publisher'])))
        result=self.reconcile(meta);self.assertTrue(result['recovered'],result)
        self.assertEqual(json.loads(lease.read_bytes())['phase'],'recovered')
        self.assertFalse(packet.exists())
        queued=state/'priority-queue'/('00-recovered-'+meta['task']+'.md')
        self.assertEqual(queued.read_bytes(),raw)
        self.assertFalse(self.reconcile(meta)['recovered'])
        self.assertEqual(queued.read_bytes(),raw)


if __name__=='__main__':unittest.main()
