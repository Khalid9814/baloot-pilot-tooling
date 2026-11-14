"""Generation landing invariants; all repositories and deployment paths private."""
import copy
import json
import os
import re
import shlex
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
SUP=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SUP))
sys.path.insert(0,str(SUP/'tests'))
from support.prep_source import read_prep
import landing as land


def report(root=None):
    return dict(version=1,candidate=str(root/'baloot-autopilot3') if root else 'fixture',seconds=1,seams=[dict(name=name,status='PASS',artifacts=[dict(path='fixture',sha256='a'*64)]) for name in sorted(land.E2E_SEAMS)])


def receipt(root):
    policy=root/'baloot-autopilot3/sup/tests/e2e/expected-failures.json'
    if not policy.exists():
        policy.parent.mkdir(parents=True,exist_ok=True);policy.write_text('{}\n')
    manifest=land.inventory(root)
    return dict(schema=1,manifest=manifest,manifest_sha256=land.digest(land.encoded(manifest)),
                checks=[dict(name=name,rc=0,log_sha256='b'*64,**({'report_sha256':land.digest(land.encoded(report()))} if name=='e2e' else {})) for name in ('selftest','e2e')],e2e=report())


class Landing(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)
        self.addCleanup(self.cleanup)
        self.tree=self.root/'tree';self.tree.mkdir()
        self.deployment=self.root/'deployed'
        self.git('init','-q');self.git('config','user.name','fixture');self.git('config','user.email','fixture@local')
        (self.tree/'source.py').write_text('original\n');self.commit()
        self.base=self.git('rev-parse','HEAD');self.git('update-ref','refs/heads/tooling',self.base)
        self.stage=self.root/'stage';(self.stage/'baloot-autopilot3/sup').mkdir(parents=True)
        shutil.copytree(SUP.parent/'units',self.stage/'baloot-autopilot3/units')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('old complete generation\n')
        (self.stage/'codex-tasks/devtools').mkdir(parents=True)
        (self.stage/'codex-tasks/devtools/helper.py').write_text('old helper\n')
        for name,kind in land.COMPANION_RUNTIME.items():
            path=self.stage/'codex-tasks'/name;path.parent.mkdir(parents=True,exist_ok=True)
            if kind=='directory':path.mkdir()
            else:path.touch()
        for name in land.COMPANION_OUTPUT_DIRS:(self.stage/'codex-tasks'/name).mkdir(exist_ok=True)
        for name in ('code_generation.py','pr_lifecycle.py'):
            shutil.copy2(SUP/name,self.stage/'baloot-autopilot3/sup'/name)
        self.sync=self.root/'commands'

    def cleanup(self):
        for p in self.root.rglob('*'):
            if not p.is_symlink() and p.is_dir():p.chmod(0o755)
        self.tmp.cleanup()

    def git(self,*args):
        env=dict(os.environ)
        for key in ('GIT_DIR','GIT_WORK_TREE'):env.pop(key,None)
        return subprocess.check_output(['git','-C',str(self.tree),*args],env=env,text=True).strip()

    def commit(self):
        self.git('add','.');self.git('-c','commit.gpgsign=false','commit','-qm','fixture')

    def install(self):
        identity=land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        return identity,live

    def test_complete_generation_pointer_retains_old_code_and_queues_real_command(self):
        old,live=self.install()
        oldroot=land.verify_active(self.deployment,self.base,live)
        (self.tree/'source.py').write_text('new candidate\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new complete generation\n')
        (self.stage/'codex-tasks/devtools/helper.py').write_text('new helper\n')
        identity=land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        active=land.verify_active(self.deployment,head,live)
        self.assertNotEqual(active,oldroot)
        self.assertEqual((oldroot/'baloot-autopilot3/prep.sh').read_text(),'old complete generation\n')
        self.assertEqual((active/'codex-tasks/devtools/helper.py').read_text(),'new helper\n')
        self.assertEqual((self.sync/('ap3-land-'+identity+'.cmd')).read_text(),'ap3-sync\n')
        self.assertEqual(self.git('rev-parse','refs/heads/tooling'),head)
        self.assertFalse((self.deployment/'pending.json').exists())

    def test_tampered_live_bytes_and_moved_tooling_are_refused(self):
        identity,live=self.install()
        with self.assertRaisesRegex(ValueError,'tooling HEAD'):
            land.verify_active(self.deployment,'f'*40,live)
        file=(self.deployment/'current').resolve()/'baloot-autopilot3/prep.sh';file.chmod(0o644);file.write_text('held unlanded edit\n')
        with self.assertRaisesRegex(ValueError,'uncommitted or unverified'):
            land.verify_active(self.deployment,self.base,live)

    def test_failed_selftest_cannot_change_ref_or_active_generation(self):
        identity,live=self.install();before=os.readlink(self.deployment/'current')
        evidence=self.root/'evidence';evidence.mkdir()
        with patch.object(land,'check_companions'),patch.object(land.subprocess,'run',return_value=subprocess.CompletedProcess([],1)):
            with self.assertRaisesRegex(ValueError,'selftest failed rc=1'):
                land.qualify(self.stage,evidence,{})
        self.assertEqual(self.git('rev-parse','refs/heads/tooling'),self.base)
        self.assertEqual(os.readlink(self.deployment/'current'),before)

    def test_source_edit_during_gate_invalidates_pass_receipts(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        (evidence/'private/e2e-report.json').write_text(json.dumps(report(self.stage)))
        def run(*args,**kwargs):
            if 'e2e/run.sh' in str(args):
                (evidence/'private/e2e-report.json').write_text(json.dumps(report(self.stage)))
            (self.stage/'codex-tasks/devtools/helper.py').write_text('edited during tests\n')
            return subprocess.CompletedProcess([],0)
        with patch.object(land,'check_companions'),patch.object(land.subprocess,'run',side_effect=run):
            with self.assertRaisesRegex(ValueError,'generation changed'):
                land.qualify(self.stage,evidence,{})

    def test_packaging_script_never_creates_candidate_bytecode(self):
        sup=self.tree/'sup';sup.mkdir()
        for name in ('landing.py','code_generation.py','pr_lifecycle.py'):
            shutil.copy2(SUP/name,sup/name)
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').write_text('fixture rules\n')
        self.commit()
        tools=self.root/'tools'
        for name in land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        env=dict(os.environ)
        for name in ('PYTHONPYCACHEPREFIX','PYTHONDONTWRITEBYTECODE','GIT_DIR','GIT_WORK_TREE'):
            env.pop(name,None)
        script='import runpy,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);module=runpy.run_path(str(Path(sys.argv[1])/"landing.py"));module["copy_candidate"](*(Path(x) for x in sys.argv[2:]))'
        child=subprocess.run([sys.executable,'-c',script,str(sup),str(self.tree),str(tools),str(self.root/'assembly')],
                             env=env,capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertEqual(self.git('status','--porcelain','--untracked-files=all','--ignored'),'')
        self.assertFalse((sup/'__pycache__').exists())

    def bootstrap_fixture(self):
        live=self.root/'legacy';shutil.copytree(self.tree,live,ignore=shutil.ignore_patterns('.git'))
        tools=self.root/'tools'
        for name in land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        services=self.root/'services';shutil.copytree(SUP.parent/'units',services)
        cron=self.root/'cron';cron.mkdir();user=cron/'user';user.write_text('')
        return live,tools,services,cron,user

    def bootstrap_check(self,fixture):
        live,tools,services,cron,user=fixture
        return land.verify_bootstrap(self.tree,live,self.base,self.deployment,services,tools,cron,user)

    def test_bootstrap_accepts_only_complete_fenced_inventory(self):
        fixture=self.bootstrap_fixture();self.bootstrap_check(fixture)
        live,tools,services,cron,user=fixture
        cases={
            'ci-feedback':'ExecStart=/bin/bash /home/khalid/work/baloot-autopilot3/sup/ci-feedback.sh',
            'fake-fence':'ExecStart=/bin/sh -c "echo /sup/run-landed.py ; /home/khalid/work/baloot-autopilot3/baloot.sh"',
            'extra-command':'ExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py baloot.sh\nExecStartPost=/bin/bash /home/khalid/work/baloot-autopilot3/prep.sh',
        }
        for name,text in cases.items():
            path=services/('extra-'+name+'.service');path.write_text('[Service]\n'+text+'\n')
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'unfenced service'):
                self.bootstrap_check(fixture)
            path.unlink()
        for name,text in {
            'dispatcher':'WorkingDirectory=/home/khalid/work/codex-tasks\nExecStart=/usr/bin/python3 -u /home/khalid/work/codex-tasks/conductor/dispatcher.py --loop',
            'proxy-relay':'WorkingDirectory=/home/khalid/work/codex-tasks/proxy-relay\nExecStart=/usr/bin/node relay.js',
        }.items():
            (services/(name+'.service')).write_text('[Service]\n'+text+'\n')
        self.bootstrap_check(fixture)
        dropin=services/'baloot-ci-feedback.service.d';dropin.mkdir();path=dropin/'override.conf'
        path.write_text('[Service]\nExecStart=relative-unsafe-command\n')
        with self.assertRaisesRegex(ValueError,'Exec override'):self.bootstrap_check(fixture)
        path.unlink()
        (services/'baloot-ci-feedback.service').unlink()
        with self.assertRaisesRegex(ValueError,'missing fenced service'):self.bootstrap_check(fixture)

    def test_bootstrap_refuses_cron_and_unreadable_user_inventory(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        for path in (user,cron/'crontab',cron/'cron.d/legacy',cron/'cron.hourly/legacy'):
            path.parent.mkdir(exist_ok=True)
            path.write_text('* * * * * /home/khalid/work/codex-tasks/conductor/state.json\n')
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'unfenced cron'):
                self.bootstrap_check(fixture)
            path.write_text('')
        with patch.object(land.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'','permission denied')):
            with self.assertRaisesRegex(ValueError,'cannot inventory user crontab'):
                land.verify_references(services,cron,None)

    def test_mutable_companion_refuses_before_bootstrap_changes_anything(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        for directory in land.ALIAS_DIRS:
            for member in ('daemon.pid','dispatcher.lock','worker.log','.other-locks/port.lock','watchdog.state.json'):
                path=tools/directory/member;path.parent.mkdir(exist_ok=True);path.write_text('mutable')
                with self.subTest(directory=directory,member=member),self.assertRaisesRegex(ValueError,'mutable companion'):
                    self.bootstrap_check(fixture)
                self.assertFalse(live.is_symlink());self.assertFalse(self.deployment.exists())
                path.unlink()
                if path.parent.name=='.other-locks':path.parent.rmdir()
        (tools/'conductor/backlog.json').write_text('{"live":true}')
        (tools/'conductor/playbook.yaml').write_text('live: true')
        self.bootstrap_check(fixture)
        self.assertNotIn('conductor',land.ALIAS_DIRS)
        self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
        land.finish_bootstrap(self.deployment,live,{name:str(tools/name) for name in land.ALIAS_DIRS})
        self.assertFalse((tools/'conductor').is_symlink())
        (tools/'conductor/backlog.json').write_text('{"live":"updated"}')
        self.assertEqual((tools/'conductor/playbook.yaml').read_text(),'live: true')

    def test_preflight_reports_all_independent_blockers_without_changes(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (tools/'devtools/one.bak').write_bytes(b'backup')
        (tools/'localci/unknown.pid').write_text('123')
        (live/'baloot-state').symlink_to(self.root/'elsewhere')
        (services/'baloot-watchdog.service').write_text('[Service]\nExecStart=/bin/bash /home/khalid/work/baloot-autopilot3/watchdog.sh\n')
        user.write_text('* * * * * /home/khalid/work/codex-tasks/devtools/gate.py\n')
        (live/'source.py').write_text('held edit')
        with self.assertRaises(land.Prerequisites) as caught:self.bootstrap_check(fixture)
        rows=caught.exception.rows
        self.assertTrue({'archive-relocation','unclassified-runtime','runtime-layout','unfenced-unit',
                         'unfenced-cron','live-tracked-change'} <= {r['class'] for r in rows})
        self.assertTrue(all(set(r)=={'class','path','why','remedy'} for r in rows))
        self.assertFalse(self.deployment.exists())
        self.assertEqual((tools/'devtools/one.bak').read_bytes(),b'backup')

    def test_reference_boundaries_and_unrelated_infrastructure(self):
        for text in ('codex-tasks/proxy-relay','codex-tasks/conductor/dispatcher.py',
                     'codex-tasks/localci-old/test','codex-tasks/devtools-other/gate.py'):
            self.assertFalse(land.references_tree(text),text)
        for terminator in ('', '/', ' ', '"', "'", ';', ':', '&&./baloot.sh', ')', '|tee', '>x', ',x'):
            for root in ('/home/khalid/work/baloot-autopilot3',
                         *(f'/home/khalid/work/codex-tasks/{name}' for name in (*land.ALIAS_DIRS,'heavy.sh'))):
                text='cat<'+root+terminator
                self.assertTrue(land.references_tree(text),text)
            for name in (*land.ALIAS_DIRS,'heavy.sh'):
                text='cd /home/khalid/work/codex-tasks; cat<'+name+terminator
                self.assertTrue(land.references_tree(text),text)
            for member in ('ACTIONS','backlog.json','state.json','dispatcher.lock','nested/task.state.json'):
                text='/home/khalid/work/codex-tasks/conductor/'+member+terminator
                self.assertTrue(land.references_tree(text),text)
            for member in ('proxy-relay','conductor/dispatcher.py'):
                text='/home/khalid/work/codex-tasks/'+member+terminator
                self.assertFalse(land.references_tree(text),text)
        for root in ('baloot-autopilot3','codex-tasks/devtools','codex-tasks/sknana-tools',
                     'codex-tasks/localci','codex-tasks/heavy.sh'):
            for suffix in ('-other','_other','2'):
                self.assertFalse(land.references_tree(root+suffix),root+suffix)
        for text in ('codex-tasks/devtools','codex-tasks/heavy.sh',
                     'baloot-autopilot3/prep.sh','codex-tasks/conductor/ACTIONS.md',
                     'codex-tasks/conductor/dispatcher.lock'):
            self.assertTrue(land.references_tree(text),text)
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        other=services/'owner-infra.service.d';other.mkdir()
        (other/'extra.conf').write_text('[Service]\nExecStart=/usr/bin/node proxy-relay.js\n')
        user.write_text('* * * * * /home/khalid/work/codex-tasks/proxy-relay/health.sh\n')
        self.bootstrap_check(fixture)
        for line in ('* * * * * cd /home/khalid/work/baloot-autopilot3&&./watchdog.sh',
                     '* * * * * cat</home/khalid/work/codex-tasks/devtools>x'):
            user.write_text(line+'\n')
            with self.assertRaisesRegex(ValueError,'unfenced cron'):self.bootstrap_check(fixture)
        user.write_text('')
        extra=services/'extra.service';extra.write_text('[Service]\nExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py baloot.sh\n')
        extra_drop=services/'extra.service.d';extra_drop.mkdir()
        (extra_drop/'override.conf').write_text('[Service]\nExecStart=relative-command\n')
        with self.assertRaisesRegex(ValueError,'Exec override'):self.bootstrap_check(fixture)
        (extra_drop/'override.conf').unlink()
        extra.write_text('[Service]\nExecStart=/bin/sh -c "(cd /home/khalid/work/baloot-autopilot3); ./watchdog.sh"\n')
        with self.assertRaisesRegex(ValueError,'unfenced service'):self.bootstrap_check(fixture)
        extra.write_text('[Service]\nWorkingDirectory=/home/khalid/work/codex-tasks\nExecStart=/bin/bash devtools/run.sh\n')
        with self.assertRaisesRegex(ValueError,'unfenced service'):self.bootstrap_check(fixture)
        extra.unlink()
        dispatcher=services/'dispatcher.service';dispatcher.write_text('[Service]\nWorkingDirectory=/home/khalid/work/codex-tasks\nExecStart=/usr/bin/python3 conductor/dispatcher.py\n')
        dispatcher_drop=services/'dispatcher.service.d';dispatcher_drop.mkdir()
        override=dispatcher_drop/'override.conf';override.write_text('[Service]\nExecStart=/bin/bash devtools/run.sh\n')
        with self.assertRaisesRegex(ValueError,'Exec override'):self.bootstrap_check(fixture)
        override.unlink()
        user.write_text('* * * * * cd /home/khalid/work/codex-tasks && bash devtools/run.sh\n')
        with self.assertRaisesRegex(ValueError,'unfenced cron'):self.bootstrap_check(fixture)
        user.write_text('')
        self.bootstrap_check(fixture)
        drop=services/'baloot-owner-telegram.service.d';drop.mkdir()
        (drop/'write-paths.conf').write_text('[Service]\nReadWritePaths=/home/khalid/work/baloot-autopilot3/.prep-claim.lock\n')
        with self.assertRaises(land.Prerequisites) as caught:self.bootstrap_check(fixture)
        self.assertIn('obsolete-write-paths',{r['class'] for r in caught.exception.rows})

    def test_archive_inventory_streams_file_hash(self):
        path=self.root/'large.bak';raw=b'archive\x00bytes'*200000
        path.write_bytes(raw)
        with patch.object(Path,'read_bytes',side_effect=AssertionError('whole-file read')):
            row=land.archive_inventory(path)['.']
        self.assertEqual(row,dict(type='file',mode=path.stat().st_mode & 0o7777,
                                  bytes=len(raw),sha256=land.digest(raw)))

    def test_archive_dry_run_apply_idempotence_hashes_and_runtime_inodes(self):
        import fcntl
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        evidence=tools/land.ARCHIVE_TREES[0];evidence.mkdir()
        (evidence/'run.log').write_bytes(b'log\x00bytes')
        (evidence/'replay.py').write_text('historical code')
        (tools/'devtools/a.bak-1').write_bytes(b'old')
        for name,kind in land.COMPANION_RUNTIME.items():
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True)
            if kind=='directory':path.mkdir();path=path/'port-5432.lock'
            path.touch()
        lock=tools/'localci/.locks/port-5432.lock'
        with lock.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB);inode=lock.stat().st_ino
            before=land.inventory(tools)
            plan=land.prepare_bootstrap(tools)
            self.assertEqual(plan['files'],3);self.assertEqual(plan['bytes'],len(b'log\x00bytesoldhistorical code'))
            self.assertEqual(land.inventory(tools),before)
            self.assertFalse((tools/'ap3-landed').exists())
            applied=land.prepare_bootstrap(tools,True)
            manifest=json.loads((Path(applied['archive'])/'manifest.json').read_text())
            for item in manifest['items']:
                self.assertEqual(land.archive_inventory(Path(applied['archive'])/'members'/item['path']),item['members'])
                self.assertFalse((tools/item['path']).exists())
            self.assertEqual(land.prepare_bootstrap(tools,True)['relocations'],0)
            self.assertEqual(lock.stat().st_ino,inode)
            # Parent exchange retains the actual held inode as runtime custody.
            self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
            land.finish_bootstrap(self.deployment,live,{n:str(tools/n) for n in land.ALIAS_DIRS})
            self.assertEqual((self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock').stat().st_ino,inode)
            with (self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock').open('rb') as contender:
                with self.assertRaises(BlockingIOError):fcntl.flock(contender,fcntl.LOCK_EX|fcntl.LOCK_NB)

    def test_archive_resume_after_interruption_and_refuse_changed_or_symlink(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (tools/'devtools/one.bak').write_bytes(b'one')
        (tools/'devtools/two.bak').write_bytes(b'two')
        rename=land.relocate;calls=[]
        def interrupted(*args):
            calls.append(args)
            if len(calls)==2:raise OSError('injected interruption')
            return rename(*args)
        with patch.object(land,'relocate',side_effect=interrupted):
            with self.assertRaisesRegex(OSError,'injected'):land.prepare_bootstrap(tools,True)
        result=land.prepare_bootstrap(tools)
        self.assertEqual(result['files'],2)
        land.prepare_bootstrap(tools,True)
        self.assertEqual(land.prepare_bootstrap(tools)['files'],0)
        (tools/'devtools/unsafe.bak').symlink_to(self.tree/'source.py')
        with self.assertRaisesRegex(ValueError,'symlink'):land.prepare_bootstrap(tools,True)

    def test_hidden_code_dependencies_are_qualified_and_archives_are_explicit(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').write_text('rules')
        for name in ('devtools/.hidden/config.json','devtools/node_modules/pkg/index.js',
                     'sknana-tools/.settings'):
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('code bytes')
        archive=tools/land.ARCHIVE_TREES[0];archive.mkdir();(archive/'old.py').write_text('historical')
        with self.assertRaises(land.Prerequisites):self.bootstrap_check(fixture)
        dest=self.root/'assembly';land.copy_candidate(self.tree,tools,dest)
        for name in ('devtools/.hidden/config.json','devtools/node_modules/pkg/index.js','sknana-tools/.settings'):
            self.assertEqual((dest/'codex-tasks'/name).read_text(),'code bytes')
        self.assertFalse((dest/'codex-tasks'/land.ARCHIVE_TREES[0]).exists())


    def test_bootstrap_checks_runtime_types_and_companion_mounts(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        (tools/'localci/.locks').write_text('wrong type')
        with self.assertRaisesRegex(ValueError,'runtime-type'):self.bootstrap_check(fixture)
        (tools/'localci/.locks').unlink()
        with patch.object(land.os.path,'ismount',side_effect=lambda p:p==tools/'devtools'):
            with self.assertRaisesRegex(ValueError,'companion-device'):self.bootstrap_check(fixture)

    def test_bootstrap_preflights_runtime_device_mount_and_symlink(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        state=live/'baloot-state';state.mkdir()
        original=Path.stat
        def foreign(path,*args,**kwargs):
            row=original(path,*args,**kwargs)
            if path==state:
                values=list(row);values[2]=row.st_dev+1
                return os.stat_result(values)
            return row
        with patch.object(Path,'stat',foreign):
            with self.assertRaisesRegex(ValueError,'crosses filesystem'):self.bootstrap_check(fixture)
        with patch.object(land.os.path,'ismount',side_effect=lambda path:path==state):
            with self.assertRaisesRegex(ValueError,'mounted'):self.bootstrap_check(fixture)
        state.rmdir();state.symlink_to(self.root/'foreign-state')
        with self.assertRaisesRegex(ValueError,'runtime symlink'):self.bootstrap_check(fixture)
        self.assertFalse(live.is_symlink());self.assertFalse(self.deployment.exists())

    def test_reused_evidence_cannot_authorize_missing_fresh_e2e_report(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        path=evidence/'private/e2e-report.json';path.write_text(json.dumps(report(self.stage)))
        with patch.object(land,'check_companions'),patch.object(land.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            with self.assertRaisesRegex(ValueError,'fresh report'):land.qualify(self.stage,evidence,{})
        self.assertFalse(path.exists())

    def test_fresh_report_hash_is_bound_into_check_row(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        path=evidence/'private/e2e-report.json'
        def run(command,**kwargs):
            if 'e2e/run.sh' in str(command):path.write_text(json.dumps(report(self.stage)))
            return subprocess.CompletedProcess([],0)
        with patch.object(land,'check_companions'),patch.object(land.subprocess,'run',side_effect=run):
            qualified=land.qualify(self.stage,evidence,{})
        check=next(row for row in qualified['checks'] if row['name']=='e2e')
        self.assertEqual(check['report_file_sha256'],land.digest(path.read_bytes()))
        self.assertEqual(check['report_sha256'],land.digest(land.encoded(qualified['e2e'])))

    def test_launcher_resolves_before_import_during_pointer_race(self):
        # argparse import switches current after Python read the old launcher.
        # Re-exec must import landing next to the resolved new launcher.
        root=self.root/'race';root.mkdir();old=root/'old';new=root/'new'
        for directory,label in ((old,'old'),(new,'new')):
            directory.mkdir();shutil.copy2(SUP/'run-landed.py',directory/'run-landed.py')
            (directory/'landing.py').write_text('print('+repr(label+' imports')+',flush=True)\nraise SystemExit(23)\n')
        pointer=root/'current';pointer.symlink_to(old)
        hook=root/'hook';hook.mkdir()
        (hook/'argparse.py').write_text('from pathlib import Path\np=Path('+repr(str(pointer))+')\np.unlink();p.symlink_to('+repr(str(new))+')\n')
        env=dict(os.environ,PYTHONPATH=str(hook),PYTHONDONTWRITEBYTECODE='1')
        child=subprocess.run([sys.executable,'-B',str(pointer/'run-landed.py')],env=env,capture_output=True,text=True)
        self.assertEqual(child.returncode,23,child.stderr)
        self.assertEqual(child.stdout,'new imports\n')

    def test_companion_snapshot_keeps_yaml_powershell_text_and_extensionless_inputs(self):
        tools=self.root/'tools'
        for name in land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        members=('conductor/playbook.yaml','sknana-tools/dc-watch.ps1',
                 'sknana-tools/FILES.txt','sknana-tools/kw-egress-inputs/config')
        for name in members:
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('required input\n')
        (tools/'conductor/daemon.pid').write_text('123')
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').touch();self.commit()
        dest=self.root/'snapshot';land.copy_candidate(self.tree,tools,dest)
        for name in members:self.assertEqual((dest/'codex-tasks'/name).read_text(),'required input\n')
        self.assertFalse((dest/'codex-tasks/conductor/daemon.pid').exists())

    def test_installed_launcher_refuses_pointer_change_after_stable_import(self):
        shutil.copy2(SUP/'run-landed.py',self.stage/'baloot-autopilot3/sup/run-landed.py')
        shutil.copy2(SUP/'landing.py',self.stage/'baloot-autopilot3/sup/landing.py')
        old,live=self.install();oldlauncher=self.deployment/'generations'/old/'baloot-autopilot3/sup/run-landed.py'
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new generation\n')
        land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        child=subprocess.run([sys.executable,'-B',str(oldlauncher),'--deployment',str(self.deployment),
                              '--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],
                             capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,1,child.stderr)
        self.assertIn('generation switched during launcher start',child.stderr)

    def test_active_receipt_cannot_substitute_e2e_report_after_check(self):
        identity,live=self.install();path=self.deployment/'receipts'/(identity+'.json')
        row=json.loads(path.read_text());row['e2e']['seconds']=2;land.save(path,row)
        with self.assertRaisesRegex(ValueError,'E2E report differs from check hash'):
            land.verify_active(self.deployment,self.base,live)

    def test_no_missing_duplicated_or_unexpected_seam_can_pass(self):
        for mutate in ('missing','duplicate','failed','new-expected','no-artifact'):
            r=report()
            if mutate=='missing':r['seams'].pop()
            elif mutate=='duplicate':r['seams'][-1]=r['seams'][0]
            elif mutate=='failed':r['seams'][0]['status']='FAIL'
            elif mutate=='new-expected':r['seams'][0].update(status='EXPECTED_FAIL',finding='unreviewed')
            else:r['seams'][0]['artifacts']=[]
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):land.validate_report(r,{})

    def test_expected_fail_ceiling_cannot_grow(self):
        path=self.tree/'sup/tests/e2e/expected-failures.json';path.parent.mkdir(parents=True)
        path.write_text(json.dumps(land.BOOTSTRAP_EXPECTED))
        self.assertEqual(land.expected_policy(self.tree,self.base),land.BOOTSTRAP_EXPECTED)
        path.write_text(json.dumps(dict(land.BOOTSTRAP_EXPECTED,regression='A6-NEW')))
        with self.assertRaisesRegex(ValueError,'grew'):land.expected_policy(self.tree,self.base)

    def test_interruption_after_ref_cas_refuses_execution_and_reconciles_once(self):
        old,live=self.install()
        (self.tree/'source.py').write_text('new\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new\n')
        original=land.os.replace
        def interrupted(source,target):
            if Path(target)==self.deployment/'current':raise OSError('injected interruption')
            return original(source,target)
        with patch.object(land.os,'replace',side_effect=interrupted):
            with self.assertRaisesRegex(OSError,'interruption'):
                land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        with self.assertRaisesRegex(ValueError,'interrupted landing'):land.verify_active(self.deployment,head,live)
        self.assertTrue(land.recover_pending(self.deployment,self.tree,head,live))
        land.verify_active(self.deployment,head,live)
        self.assertEqual(len(list(self.sync.glob('*.cmd'))),2)

    def test_bootstrap_exchange_is_atomic_and_preserves_runtime(self):
        live=self.root/'legacy';live.mkdir();(live/'baloot-state').mkdir();(live/'baloot-state/evidence').write_text('retained\n')
        (live/'.prep-23.lock').write_text('existing slot lock\n')
        self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
        land.finish_bootstrap(self.deployment,live)
        self.assertTrue(live.is_symlink())
        self.assertEqual(live.resolve(),self.stage/'baloot-autopilot3')
        self.assertEqual((self.deployment/'runtime/baloot-state/evidence').read_text(),'retained\n')
        self.assertEqual((self.deployment/'runtime/.prep-23.lock').read_text(),'existing slot lock\n')
        land.finish_bootstrap(self.deployment,live)  # restart is idempotent

    def test_every_declared_companion_missing_is_refused_before_imports(self):
        tools=self.stage/'codex-tasks/devtools'
        for name in land.REQUIRED:(tools/name).write_text('')
        for name in land.REQUIRED:
            path=tools/name;path.unlink()
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'missing devtools companion: '+name.replace('.','\\.')):
                land.check_companions(self.stage)
            path.write_text('')

    def test_candidate_import_cannot_write_outside_private_test_state(self):
        tools=self.stage/'codex-tasks/devtools'
        for name in land.REQUIRED:(tools/name).write_text('')
        (tools/'helper.py').write_text('# valid fixture companion\n')
        marker=self.stage/'baloot-autopilot3/UNLANDED-WRITE'
        (tools/'gate.py').write_text('from pathlib import Path\nPath('+repr(str(marker))+').write_text("unsafe import")\n')
        shutil.copy2(SUP/'test-isolated.sh',self.stage/'baloot-autopilot3/sup/test-isolated.sh')
        shutil.copy2(SUP/'test-network-filter.py',self.stage/'baloot-autopilot3/sup/test-network-filter.py')
        with self.assertRaisesRegex(ValueError,'Read-only file system'):
            land.check_companions(self.stage)
        self.assertFalse(marker.exists())

    def test_health_reports_generation_mismatch(self):
        import health_invariants as health
        identity,live=self.install()
        with patch.object(health.subprocess,'check_output',return_value='f'*40+'\n'):
            self.assertEqual(health.landed_alerts(self.deployment,self.tree/'.git',live)['landed-generation'][0],'CRIT')

    def test_frozen_evidence_identity_needs_no_git_checkout_and_matches_installed_modes(self):
        import primary_evidence
        from code_generation import source_generation
        land.seal_candidate_identity(self.stage,self.base)
        row=json.loads((self.stage/'generation.json').read_text())
        with patch.object(primary_evidence,'__file__',str(self.stage/'baloot-autopilot3/sup/primary_evidence.py')):
            self.assertEqual(primary_evidence.tooling_generation(),row['generation'])
        for path in self.stage.rglob('*'):
            if path.is_file():path.chmod(path.stat().st_mode & ~0o222)
        self.assertEqual(source_generation(self.stage,commit=self.base)['generation'],row['generation'])

    def test_explicit_candidate_roots_keep_the_wire_identity_after_relocation(self):
        from code_generation import source_generation
        pilot=self.root/'candidate';tasks=self.root/'companions'
        shutil.copytree(self.stage/'baloot-autopilot3',pilot)
        shutil.copytree(self.stage/'codex-tasks',tasks)
        expected=source_generation(self.stage,commit=self.base)
        self.assertEqual(source_generation(self.root,pilot=pilot,tasks=tasks,commit=self.base),expected)

    def test_production_root_lock_declarations_have_runtime_mounts(self):
        found=set()
        for name in ('baloot.sh','prep.sh','watchdog.sh','heavy.sh','gate.sh',
                     'tracker-merge.sh','sup/main-baseline.sh'):
            found.update(re.findall(r'\$(?:A|D)/(\.[A-Za-z0-9][A-Za-z0-9.-]*\.lock(?:\.\d+)?)',
                                   (SUP.parent/name).read_text()))
        self.assertTrue(found)
        self.assertFalse(found-set(land.RUNTIME_FILES),found-set(land.RUNTIME_FILES))
        self.assertIn('sup/.ci-feedback-seen',land.RUNTIME_FILES)
        self.assertIn('SEEN=$D/sup/.ci-feedback-seen',(SUP/'ci-feedback.sh').read_text())
        land.check_unit_launchers(SUP.parent/'units')

    def test_smoke_translates_nested_evidence_prefix_once_and_paths_exist(self):
        from systemd_landing_smoke import translator, properties, prepare_fixture
        # The supervisor's evidence path contains the production tools prefix.
        nested='/home/khalid/work/codex-tasks/repair12/b0/live-smoke/private'
        translate=translator({'/home/khalid/work/baloot-autopilot3':nested+'/live',
                              '/home/khalid/work/ap3-landed':nested+'/deployed',
                              '/home/khalid/work/codex-tasks':nested+'/tools'})
        self.assertEqual(translate('/home/khalid/work/baloot-autopilot3'),nested+'/live')
        identity,live,tools=prepare_fixture(self)
        translate=translator({'/home/khalid/work/baloot-autopilot3':live,
                              '/home/khalid/work/ap3-landed':self.deployment,
                              '/home/khalid/work/codex-tasks':tools})
        props=properties(SUP.parent/'units/baloot-owner-telegram.service',translate)
        for prop in props:
            if prop.startswith('WorkingDirectory='):
                self.assertEqual(Path(prop.split('=',1)[1]),live)
                self.assertTrue(live.is_dir())
            if prop.startswith('ReadWritePaths='):
                for path in prop.split('=',1)[1].split():
                    self.assertTrue(Path(path.lstrip('-')).exists(),path)

    def test_unit_capability_conflicts_refuse_before_any_gate_execution(self):
        units=self.stage/'baloot-autopilot3/units'
        conflicts=('PrivateTmp=yes','ProtectSystem=strict','ProtectHome=read-only',
                   'ReadWritePaths=/tmp','ReadOnlyPaths=/home','BindReadOnlyPaths=/etc',
                   'TemporaryFileSystem=/tmp','PrivateUsers=yes','PrivateMounts=yes',
                   'RestrictNamespaces=~user','SystemCallFilter=~@mount',
                   'CapabilityBoundingSet=','RootDirectory=/tmp','PrivateNetwork=yes',
                   'ExecStartPre=/bin/true')
        for unit in land.FENCED_UNITS:
            path=units/(unit+'.service');original=path.read_text()
            for prop in conflicts:
                with self.subTest(unit=unit,property=prop):
                    path.write_text(original+'\n[Service]\n'+prop+'\n')
                    with patch.object(land,'check_companions') as imports,patch.object(land.subprocess,'run') as execute:
                        with self.assertRaisesRegex(ValueError,'launcher capability conflict'):
                            land.qualify(self.stage,self.root/'unused',{})
                        imports.assert_not_called();execute.assert_not_called()
            path.write_text(original)
        land.check_unit_launchers(units)
        for prop in ('NoNewPrivileges=yes','UMask=0077'):
            owner=units/'baloot-owner-telegram.service';original=owner.read_text()
            owner.write_text(original.replace(prop,prop.split('=')[0]+'=no'))
            with self.assertRaisesRegex(ValueError,'owner launcher requires'):land.check_unit_launchers(units)
            owner.write_text(original)
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        drop=services/'baloot-owner-telegram.service.d';drop.mkdir()
        (drop/'sandbox.conf').write_text('[Service]\nPrivateTmp=yes\n')
        with self.assertRaisesRegex(ValueError,'launcher-capability'):self.bootstrap_check(fixture)

    def test_smoke_preserves_all_reviewed_properties_and_entry_arguments(self):
        from systemd_landing_smoke import properties,launcher_command
        for unit,entry in zip(land.FENCED_UNITS,land.SERVICE_ENTRIES):
            path=SUP.parent/'units'/(unit+'.service')
            props=land.service_properties(path.read_text())
            self.assertEqual(properties(path,lambda v:v),[k+'='+v for k,v in props
                if not k.startswith('Exec') and k not in ('Restart','RestartSec')])
            argv=launcher_command(path,lambda v:v,self,self.root/'live')
            expected=shlex.split(next(v for k,v in props if k=='ExecStart'))
            self.assertEqual(argv[:3],expected[:3]);self.assertEqual(argv[9:],[v.replace('%i','1') for v in expected[3:]])
        owner=SUP.parent/'units/baloot-owner-telegram.service'
        self.assertEqual(launcher_command(owner,lambda v:v,self,self.root/'live')[-2:],['sup/owner_telegram.py','poll'])
        self.assertIn('NoNewPrivileges=yes',properties(owner,lambda v:v))
        self.assertIn('UMask=0077',properties(owner,lambda v:v))
        with self.assertRaises(Exception):land.service_properties('[Service]\nPrivateTmp=yes\nPrivateTmp=no\n')

    def test_owner_protects_host_home_system_receipts_and_private_temps(self):
        from systemd_landing_smoke import prepare_fixture
        identity,live,tools=prepare_fixture(self)
        outside=self.root/'host-data';outside.mkdir();(outside/'marker').write_text('host marker')
        (self.deployment/'owner-marker').write_text('host marker')
        guards=dict(readonly=['/home/ap3-smoke-readonly/marker','/etc/ap3-smoke-readonly/marker'],
                    hidden=[str(outside/'marker'),'/var/tmp/marker'])
        command=['bwrap','--bind','/','/','--dev-bind','/dev','/dev','--tmpfs','/home','--tmpfs','/etc',
                 '--bind',str(outside),'/home/ap3-smoke-readonly',
                 '--bind',str(outside),'/etc/ap3-smoke-readonly','--bind',str(outside),'/var/tmp',
                 '--setenv','AP3_SMOKE_GUARDS',json.dumps(guards),'--',sys.executable,'-B',str(live/'sup/run-landed.py'),
                 '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
                 '--live',str(live),'sup/owner_telegram.py','poll']
        child=subprocess.run(command,capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stdout+child.stderr)
        self.assertIn('PASS launcher',child.stdout)
        self.assertEqual((outside/'marker').read_text(),'host marker')
        self.assertEqual((self.deployment/'owner-marker').read_text(),'host marker')
        # The same hardened entry still refuses a foreign tooling generation.
        (self.tree/'source.py').write_text('new tooling commit');self.commit()
        self.git('update-ref','refs/heads/tooling',self.git('rev-parse','HEAD'))
        denied=subprocess.run(command,capture_output=True,text=True,timeout=15)
        self.assertNotEqual(denied.returncode,0);self.assertIn('tooling HEAD',denied.stderr)
        self.git('update-ref','refs/heads/tooling',self.base)
        (self.deployment/'receipts'/(identity+'.json')).write_text('{}')
        denied=subprocess.run(command,capture_output=True,text=True,timeout=15)
        self.assertNotEqual(denied.returncode,0);self.assertNotIn('PASS launcher',denied.stdout)

    def test_all_launchers_use_bootstrap_runtime_and_systemd_write_grants(self):
        from systemd_landing_smoke import prepare_fixture, RUNTIME_PROBES
        identity,live,tools=prepare_fixture(self)
        runtime=self.deployment/'runtime'
        retained=runtime/'autoreview/done/retained';inode=retained.stat().st_ino
        # Same read-only outer filesystem and explicit writable custody as the
        # hardened owner unit. Real systemd (bus/CHDIR/PrivateTmp) is a separate
        # mandatory supervisor gate; this exercises the actual nested mounts.
        scratch=self.root/'tmp';scratch.mkdir()
        outer=['bwrap','--ro-bind','/','/','--dev-bind','/dev','/dev','--proc','/proc',
               '--bind',str(scratch),str(scratch),'--setenv','TMPDIR',str(scratch)]
        for path in (runtime,tools,*(self.deployment/'bootstrap-companions'/n for n in land.COMPANION_RUNTIME)):
            outer+=['--bind',str(path),str(path)]
        for entry in land.ENTRIES:
            with self.subTest(entry=entry):
                child=subprocess.run(outer+['--',sys.executable,'-B',str(live/'sup/run-landed.py'),
                    '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
                    '--live',str(live),entry],capture_output=True,text=True,timeout=15)
                self.assertEqual(child.returncode,0,child.stdout+child.stderr)
                self.assertIn('PASS launcher',child.stdout)
        self.assertEqual(retained.read_text(),'retained job');self.assertEqual(retained.stat().st_ino,inode)
        for name in RUNTIME_PROBES:
            path=runtime/Path(name).with_name(Path(name).name+'.renamed')
            self.assertEqual(path.read_text(),'runtime',name)
        self.assertEqual((tools/'localci-reports/probe').read_text(),'runtime')
        self.assertEqual(land.inventory(self.deployment/'current'),receipt(self.stage)['manifest'])

    def test_fresh_review_runtime_does_not_inherit_sealed_modes_or_pin_job_state(self):
        from systemd_landing_smoke import prepare_fixture
        identity,live,tools=prepare_fixture(self)
        review=self.deployment/'runtime/autoreview'
        shutil.rmtree(review)
        child=subprocess.run([sys.executable,'-B',str(live/'sup/run-landed.py'),
            '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
            '--live',str(live),'governor.py'],capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertTrue(review.stat().st_mode & 0o200)
        for name in ('done/x','logs/x','fullcheck/x','attempts/x','failed/x','cloud/results/x',
                     'cloud/passpending-x','cloud/dispatch.log','cloud/.policy.x/source.md'):
            self.assertTrue(land.pilot_runtime_member('autoreview/'+name),name)
        for name in ('MODE','cloud/system.md','cloud/pool'):
            self.assertFalse(land.pilot_runtime_member('autoreview/'+name),name)

    def test_copy_candidate_excludes_host_local_jobs_but_keeps_review_policy(self):
        for name in ('autoreview/done/job','autoreview/cloud/results/job.json','autoreview/autoreview.log',
                     'autoreview/cloud/.policy.x/source.md','autoreview/.scan.lock','tracker.log'):
            path=self.tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('host state')
        for name in ('autoreview/MODE','autoreview/cloud/system.md','autoreview/cloud/pool'):
            path=self.tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('policy')
        tools=self.root/'tools'
        for name in land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        assembled=land.copy_candidate(self.tree,tools,self.root/'assembled')
        self.assertFalse((assembled/'autoreview/done/job').exists())
        self.assertFalse((assembled/'autoreview/cloud/results/job.json').exists())
        self.assertFalse((assembled/'autoreview/cloud/.policy.x/source.md').exists())
        self.assertFalse((assembled/'autoreview/.scan.lock').exists())
        self.assertFalse((assembled/'autoreview/autoreview.log').exists())
        self.assertEqual((assembled/'tracker.log').read_text(),'')
        self.assertEqual((assembled/'autoreview/cloud/system.md').read_text(),'policy')
        self.assertEqual((assembled/'autoreview/cloud/pool').read_text(),'policy')

    def test_landed_stack_writer_proposes_policy_update_in_runtime(self):
        state=self.root/'state'
        child=subprocess.run(['bash',str(SUP/'add-stack.sh'),'12,13','TASK-A,TASK-B','reviewed-url'],
            env=dict(os.environ,AP3_LANDED_GENERATION='fixture',BALOOT_STATE=str(state)),
            capture_output=True,text=True,timeout=10)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertEqual(json.loads((state/'stack-proposals/12-13.json').read_text()),
                         dict(prs=[12,13],tasks=['TASK-A','TASK-B'],decision='reviewed-url'))
        tracker=(SUP.parent/'tracker-merge.sh').read_text()
        self.assertIn('T=$D/baloot-state/tracker/merge-$pr.tsv',tracker)
        self.assertNotIn('$D/runs/i1476',tracker)

    def test_watchdog_manager_jobs_reenter_launcher_and_keep_budgets(self):
        # Execute the actual scheduler function. The captured command is the
        # manager boundary; a direct script there loses the parent's mounts.
        text=(SUP.parent/'watchdog.sh').read_text()
        function=text[text.index('submit() {'):text.index('submit delivery ')]
        launch=self.root/'pilot/sup/run-landed.py';launch.parent.mkdir(parents=True)
        from sup.tests.health_fixture import install_health
        install_health(launch.parent.parent)
        script='''set -eu
A=$TEST_PILOT
timeout() { shift 3; "$@"; }
systemd-run() { printf '%s\\0' "$@" >> "$CAPTURE"; printf '\\n' >> "$CAPTURE"; }
'''+function+'''
submit delivery 45 python3 "$A/sup/request-delivery.py"
submit selftest 1850 bash "$A/watchdog.sh" --selftest
'''
        capture=self.root/'argv'
        child=subprocess.run(['bash','-c',script],env=dict(os.environ,TEST_PILOT=str(launch.parent.parent),CAPTURE=str(capture)),capture_output=True,text=True,timeout=10)
        self.assertEqual(child.returncode,0,child.stderr)
        commands=[line.split('\0')[:-1] for line in capture.read_text().splitlines()]
        self.assertEqual(len(commands),2)
        for argv,budget,entry,arguments in ((commands[0],45,'sup/request-delivery.py',[]),
                                           (commands[1],1850,'watchdog.sh',['--selftest'])):
            self.assertIn('--property=TimeoutStartSec='+str(budget),argv)
            index=argv.index('/usr/bin/python3')
            self.assertEqual(argv[index:],['/usr/bin/python3','-B',str(launch),entry,*arguments])
        # Every other production scheduling site names the same launcher;
        # no pilot helper body may be handed directly to the user manager.
        for name in ('baloot.sh','prep.sh','sup/queue-gate.sh','sup/github-ask.sh',
                     'sup/owner-ask.py','sup/plan-reminders.py'):
            source=(SUP.parent/name).read_text()
            for line in source.splitlines():
                if 'systemd-run' in line and any(p in line for p in ('clean-runs.sh','tracker-merge.sh','wake-supervisor.sh')):
                    self.assertIn('run-landed.py',line,(name,line))
        for entry in land.HELPER_ENTRIES:
            self.assertIn(entry,land.ENTRIES)
            self.assertTrue(land.fenced_command('/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py '+entry))

    def test_retained_notification_outbox_upgrades_raw_manager_command(self):
        from owner_requests import Requests,publish_question
        state=self.root/'state';state.mkdir();queue=Requests(state,100)
        with queue.transaction():
            queue.save(dict(active=dict(kind='MERGE-APPROVAL',pr=7,head='a'*40,
                requested=100,attempt=1),retired=[],ruleset_next=None))
        legacy='/home/khalid/work/baloot-autopilot3/sup/wake-supervisor.sh'
        with patch('owner_requests.time.time',return_value=100),patch('owner_requests.subprocess.run',return_value=subprocess.CompletedProcess([],0)) as dispatch:
            publish_question(self.root/'outbox','private question','private-key',
                             ['systemd-run','--user','--collect','--quiet','bash',legacy],state=state)
        argv=dispatch.call_args.args[0];index=argv.index('/usr/bin/python3')
        self.assertEqual(argv[index:index+4],['/usr/bin/python3','-B',
            '/home/khalid/work/baloot-autopilot3/sup/run-landed.py','sup/wake-supervisor.sh'])
        self.assertNotIn(legacy,argv)
        self.assertIn('--property=RuntimeMaxSec=25',argv)

    def test_launcher_opens_production_locks_and_logs_but_refuses_source_write(self):
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        slot_line=next(line for line in read_prep((SUP.parent/'prep.sh')).splitlines()
                       if line.startswith('exec ') and '.prep-$SLOT.lock' in line)
        watchdog_lines=[line for line in (SUP.parent/'watchdog.sh').read_text().splitlines()
                        if re.match(r'\s*exec [89]>',line)]
        script='set -eu\nA=$LIVE; D=$LIVE; SLOT=23\n'+slot_line+'\nflock -n 9\nexec 9>&-\n'
        script+='\n'.join(watchdog_lines)+'\nexec 8>&-; exec 9>&-\n'
        script+='for name in '+ ' '.join(land.RUNTIME_FILES)+'; do printf runtime >> "$LIVE/$name"; done\n'
        script+='if printf unlanded > "$LIVE/prep.sh" 2>/dev/null; then exit 99; fi\n'
        (self.stage/'baloot-autopilot3/baloot.sh').write_text(script)
        (self.stage/'baloot-autopilot3/autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(self.stage/'baloot-autopilot3'/name).mkdir()
        for name in land.RUNTIME_FILES:
            path=self.stage/'baloot-autopilot3'/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        child=subprocess.run([sys.executable,str(SUP/'run-landed.py'),'--deployment',str(self.deployment),
                              '--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],
                             env=dict(os.environ,LIVE=str(live)),capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertTrue((self.deployment/'runtime/.prep-23.lock').is_file())
        for name in land.RUNTIME_FILES:self.assertEqual((self.deployment/'runtime'/name).read_text(),'runtime')
        self.assertEqual((live/'prep.sh').read_text(),'old complete generation\n')

    def test_companion_runtime_bind_uses_original_held_lock_inode(self):
        import fcntl
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        pilot=self.stage/'baloot-autopilot3'
        (pilot/'autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(pilot/name).mkdir()
        for name in land.RUNTIME_FILES:
            path=pilot/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        lock=self.deployment/'bootstrap-companions/localci/.locks/port-5432.lock'
        lock.parent.mkdir(parents=True);lock.touch();inode=lock.stat().st_ino
        (pilot/'governor.py').write_text("""import os,fcntl
from pathlib import Path
p=Path(os.environ['PILOT_TEST_TOOLS_ROOT'])/'localci/.locks/port-5432.lock'
assert p.stat().st_ino==int(os.environ['LOCK_INODE'])
with p.open('a') as f:
 try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:pass
 else:raise AssertionError('held exclusion lost')
 f.write('runtime')
with (Path(os.environ['PILOT_TEST_TOOLS_ROOT'])/'sknana-tools/.cmdlink.sh.safe-edit.lock').open('a') as f:f.write('runtime')
""")
        with lock.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
            child=subprocess.run([sys.executable,str(SUP/'run-landed.py'),'--deployment',str(self.deployment),
                                  '--tooling',str(self.tree/'.git'),'--live',str(live),'governor.py'],
                                 env=dict(os.environ,LOCK_INODE=str(inode)),capture_output=True,text=True,timeout=15)
            self.assertEqual(child.returncode,0,child.stderr)
            self.assertEqual(lock.read_text(),'runtime')

    def test_archive_refuses_a_held_lock_even_in_historical_evidence(self):
        import fcntl
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        path=tools/'devtools/held.bak';path.write_bytes(b'held')
        with path.open('rb') as held:
            fcntl.flock(held,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with self.assertRaisesRegex(ValueError,'held lock'):land.prepare_bootstrap(tools,True)
        self.assertEqual(path.read_bytes(),b'held')
        self.assertFalse((tools/'ap3-landed').exists())

    def test_relocation_never_overwrites_an_existing_archive_member(self):
        source=self.root/'source.bak';source.write_bytes(b'preserve source')
        target=self.root/'target';target.write_bytes(b'preserve target')
        with self.assertRaises(OSError):land.relocate(source,target)
        self.assertEqual(source.read_bytes(),b'preserve source')
        self.assertEqual(target.read_bytes(),b'preserve target')

    def test_running_service_keeps_old_pilot_and_companion_after_pointer_switch(self):
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        aliases=self.root/'tools';aliases.mkdir()
        companion=aliases/'devtools';companion.symlink_to(self.deployment/'current/codex-tasks/devtools')
        ready=self.root/'ready';resume=self.root/'resume'
        script='''#!/bin/bash
set -eu
touch "$READY"
while [ ! -f "$RESUME" ]; do sleep .02; done
cat "$LIVE/prep.sh" "$TOOLS/helper.py"
'''
        (self.stage/'baloot-autopilot3/baloot.sh').write_text(script)
        (self.stage/'baloot-autopilot3/autoreview').mkdir()
        for name in ('baloot-state','baloot-runs'):(self.stage/'baloot-autopilot3'/name).mkdir()
        for name in land.RUNTIME_FILES:
            path=self.stage/'baloot-autopilot3'/name;path.parent.mkdir(parents=True,exist_ok=True);path.touch()
        land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync,companion_aliases={'devtools':str(companion)})
        env=dict(os.environ,READY=str(ready),RESUME=str(resume),LIVE=str(live),TOOLS=str(companion))
        child=subprocess.Popen([sys.executable,str(SUP/'run-landed.py'),'--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        self.addCleanup(lambda:child.kill() if child.poll() is None else None)
        deadline=time.monotonic()+10
        while not ready.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        self.assertTrue(ready.exists(),child.communicate(timeout=1) if child.poll() is not None else 'launcher deadline')
        (self.tree/'source.py').write_text('next\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new pilot\n')
        (self.stage/'codex-tasks/devtools/helper.py').write_text('new helper\n')
        land.activate(self.stage,receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        resume.touch();stdout,stderr=child.communicate(timeout=10)
        self.assertEqual(child.returncode,0,stderr)
        self.assertEqual(stdout,'old complete generation\nold helper\n')
        self.assertEqual((companion/'helper.py').read_text(),'new helper\n')


if __name__=='__main__':unittest.main()
