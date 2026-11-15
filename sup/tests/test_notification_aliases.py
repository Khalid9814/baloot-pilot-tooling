"""Hosted real bootstrap/launcher and independently bound worker runtime aliases."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SUP=Path(__file__).resolve().parents[1];sys.path.insert(0,str(SUP));sys.path.insert(0,str(SUP/'tests'))
from sup.tests import test_landing as fixture
from sup.tests.notification_fixture import install_helpers
from systemd_landing_smoke import prepare_fixture


class LandedAliases(unittest.TestCase):
    setUp=fixture.Landing.setUp
    cleanup=fixture.Landing.cleanup
    git=fixture.Landing.git
    commit=fixture.Landing.commit

    def prepare(self):
        _,self.live,_=prepare_fixture(self)
        pilot=self.stage/'baloot-autopilot3';install_helpers(pilot)
        (pilot/'watchdog.sh').write_text((SUP.parent/'watchdog.sh').read_text().replace('/home/khalid/work/baloot-autopilot3',str(self.live)))
        probe='''import datetime as dt,json,os,re,subprocess,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from watchdog_parts.notification_delivery import Delivery
from watchdog_parts.publication import publish
live=Path(LIVE);qualified=Path(__file__).resolve().parents[1]
assert live.is_symlink() and live.resolve()==qualified
assert qualified.parent.name=='current' and os.environ['AP3_LANDED_GENERATION']
assert (live/'baloot-state').samefile(Path(os.environ['BALOOT_STATE']))
assert not (qualified/'baloot-state').is_symlink()
w=live/'baloot-state/watchdog';w.mkdir(exist_ok=True)
now=dt.datetime.now(dt.timezone.utc)
scope=dict(A=str(live),S=str(live/'baloot-state'),W=str(w),Path=Path,json=json,os=os,re=re,now=now,
 alerts={'fixture':('WARN','qualified alias notification')},sources={'fixture':'fixture'},
 outcomes={'fixture':'healthy'},inhibited_keys=set(),incidents={},capture_source=lambda:None)
scope['parse']=lambda v:dt.datetime.strptime(v,'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc)
scope['mins']=lambda v:(now-v).total_seconds()/60
publish(scope,True)
result=subprocess.run(['bash',str(live/'watchdog.sh'),'--deliver',str(w/'pending.txt')],capture_output=True,text=True,timeout=12,
 env=dict(os.environ,BALOOT_NOTIFY='0'))
assert result.returncode==0,result.stderr
store=Delivery(live)
assert store.pilot==qualified and not store.ids()
assert len(list((store.root/'history').iterdir()))==1
assert not (w/'pending.txt').exists() and not (w/'outbox.txt').exists()
print('PASS qualified notification aliases')
'''.replace('LIVE',repr(str(self.live)))
        (pilot/'sup/notification_alias_probe.py').write_text(probe)
        self.identity=fixture.land.activate(self.stage,fixture.receipt(self.stage),self.deployment,self.tree,
            self.base,self.base,sync_queue=self.sync)
        return self.deployment/'runtime/baloot-state'

    def launch(self,entry,*args):
        return subprocess.run([sys.executable,'-B',str(self.live/'sup/run-landed.py'),
            '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),'--live',str(self.live),entry,*map(str,args)],
            env=dict(os.environ,BALOOT_NOTIFY='0'),capture_output=True,text=True,timeout=20)

    def test_bootstrap_live_alias_and_real_pinned_launcher_use_actual_publisher_and_watchdog(self):
        state=self.prepare();result=self.launch('sup/notification_alias_probe.py')
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('PASS qualified notification aliases',result.stdout)
        self.assertEqual(len(list((state/'watchdog/delivery/history').iterdir())),1)
        self.assertEqual(fixture.land.verify_active(self.deployment,self.base,self.live),self.live.resolve().parent)

    def test_wrong_code_alias_is_refused_by_actual_delivery_cli_inside_launcher(self):
        self.prepare();foreign=self.root/'foreign';foreign.mkdir();wrong=self.root/'wrong';wrong.symlink_to(foreign)
        result=self.launch('sup/watchdog_parts/notification_delivery.py','import',wrong)
        self.assertNotEqual(result.returncode,0);self.assertIn('notification delivery retained: ValueError',result.stderr)
        self.assertEqual(list(foreign.iterdir()),[])

    def test_watchdog_directory_symlink_is_refused_before_publisher_lock_or_journal_write(self):
        state=self.prepare();outside=self.root/'outside';outside.mkdir();(state/'watchdog').symlink_to(outside)
        result=self.launch('sup/notification_alias_probe.py')
        self.assertNotEqual(result.returncode,0);self.assertIn('symlink',result.stderr)
        self.assertEqual(list(outside.iterdir()),[])

    def test_alias_normalization_does_not_follow_pending_or_spool_descendant_links(self):
        state=self.prepare();watchdog=state/'watchdog';watchdog.mkdir()
        outside=self.root/'outside';outside.mkdir();target=outside/'alert.txt';target.write_text('WARNING: retained outside\n')
        for name in ('pending.txt','spool'):
            with self.subTest(name=name):
                link=watchdog/name;link.symlink_to(target if name=='pending.txt' else outside)
                result=self.launch('sup/watchdog_parts/notification_delivery.py','import',self.live)
                self.assertNotEqual(result.returncode,0);self.assertTrue(link.is_symlink());link.unlink()
                self.assertEqual(target.read_text(),'WARNING: retained outside\n')


class WorkerAliases(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.host=self.root/'host';(self.host/'baloot-autopilot3/baloot-state/watchdog').mkdir(parents=True)
        staging=self.root/'staging';(staging/'sup').mkdir(parents=True);install_helpers(staging)
        shutil.copy2(SUP/'code_generation.py',staging/'sup/code_generation.py')
        from code_generation import materialize
        contents={'baloot-autopilot3/'+p.relative_to(staging).as_posix():p.read_bytes() for p in staging.rglob('*') if p.is_file()}
        self.generation=materialize(self.host,contents,'a'*40)
        self.pilot=self.generation/'baloot-autopilot3';self.alias=self.root/'worker-code';self.alias.symlink_to(self.pilot)
        self.state=self.host/'baloot-autopilot3/baloot-state'
        self.addCleanup(self.writable)

    def writable(self):
        for p in self.root.rglob('*'):
            if not p.is_symlink() and p.is_dir():p.chmod(0o755)

    def invoke(self,*args):
        return subprocess.run([sys.executable,'-B',str(self.pilot/'sup/watchdog_parts/notification_delivery.py'),*map(str,args)],
            cwd=self.root,env=dict(os.environ,PYTHONPATH='',BALOOT_NOTIFY='0'),capture_output=True,text=True,timeout=10)

    def test_actual_generation_manifest_authorizes_only_its_canonical_state_alias(self):
        self.assertTrue((self.pilot/'baloot-state').is_symlink())
        pending=self.state/'watchdog/pending.txt';pending.write_text('WARNING: approved runtime alias\n')
        result=self.invoke('import',self.alias,self.alias/'baloot-state/watchdog/pending.txt')
        self.assertEqual(result.returncode,0,result.stderr)
        result=self.invoke('telegram',self.alias,self.alias/'baloot-state/watchdog/pending.txt')
        self.assertEqual(result.returncode,0,result.stderr)
        result=self.invoke('project',self.alias);self.assertEqual(result.returncode,0,result.stderr)
        self.assertFalse(pending.exists());self.assertEqual(len(list((self.state/'watchdog/delivery/history').iterdir())),1)

    def test_runtime_escape_alias_or_changed_bound_manifest_is_never_accepted(self):
        outside=self.root/'outside';outside.mkdir();self.pilot.chmod(0o755)
        alias=self.pilot/'baloot-state';alias.unlink();alias.symlink_to(outside);self.pilot.chmod(0o555)
        result=self.invoke('import',self.alias)
        self.assertNotEqual(result.returncode,0);self.assertEqual(list(outside.iterdir()),[])
        self.pilot.chmod(0o755);alias.unlink();alias.symlink_to(self.state);self.pilot.chmod(0o555)
        pointer=self.host/'codex-tasks/.ap3-current.json';row=json.loads(pointer.read_text());row['manifest_sha256']='0'*64;pointer.write_text(json.dumps(row))
        result=self.invoke('import',self.alias)
        self.assertNotEqual(result.returncode,0);self.assertIn('retained',result.stderr)
        self.assertFalse((self.state/'watchdog/delivery').exists())


if __name__=='__main__':unittest.main()
