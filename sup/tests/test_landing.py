"""Generation landing invariants; all repositories and deployment paths private."""
import copy
import json
import os
import re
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
import landing as land


def report():
    return dict(version=1,seconds=1,seams=[dict(name=name,status='PASS',artifacts=[dict(path='fixture',sha256='a'*64)]) for name in sorted(land.E2E_SEAMS)])


def receipt(root):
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
        (self.stage/'baloot-autopilot3/prep.sh').write_text('old complete generation\n')
        (self.stage/'codex-tasks/devtools').mkdir(parents=True)
        (self.stage/'codex-tasks/devtools/helper.py').write_text('old helper\n')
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
        (evidence/'private/e2e-report.json').write_text(json.dumps(report()))
        def run(*args,**kwargs):
            if 'e2e/run.sh' in str(args):
                (evidence/'private/e2e-report.json').write_text(json.dumps(report()))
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
            'dispatcher':'ExecStart=/usr/bin/python3 /home/khalid/work/codex-tasks/conductor/dispatcher.py --loop',
            'proxy-relay':'WorkingDirectory=/home/khalid/work/codex-tasks/proxy-relay\nExecStart=/usr/bin/node relay.js',
            'fake-fence':'ExecStart=/bin/sh -c "echo /sup/run-landed.py ; /home/khalid/work/baloot-autopilot3/baloot.sh"',
            'extra-command':'ExecStart=/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py baloot.sh\nExecStartPost=/bin/bash /home/khalid/work/baloot-autopilot3/prep.sh',
        }
        for name,text in cases.items():
            path=services/('extra-'+name+'.service');path.write_text('[Service]\n'+text+'\n')
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'unfenced service'):
                self.bootstrap_check(fixture)
            path.unlink()
        dropin=services/'extra.service.d';dropin.mkdir();path=dropin/'override.conf'
        path.write_text('[Service]\nExecStart=relative-unsafe-command\n')
        with self.assertRaisesRegex(ValueError,'Exec override'):self.bootstrap_check(fixture)
        path.unlink()
        (services/'baloot-ci-feedback.service').unlink()
        with self.assertRaisesRegex(ValueError,'missing fenced service'):self.bootstrap_check(fixture)

    def test_bootstrap_refuses_cron_and_unreadable_user_inventory(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        for path in (user,cron/'crontab',cron/'cron.d/legacy',cron/'cron.hourly/legacy'):
            path.parent.mkdir(exist_ok=True)
            path.write_text('* * * * * /home/khalid/work/codex-tasks/conductor/dispatcher.py\n')
            with self.subTest(path=path),self.assertRaisesRegex(ValueError,'unfenced cron'):
                self.bootstrap_check(fixture)
            path.write_text('')
        with patch.object(land.subprocess,'run',return_value=subprocess.CompletedProcess([],1,'','permission denied')):
            with self.assertRaisesRegex(ValueError,'cannot inventory user crontab'):
                land.verify_references(services,cron,None)

    def test_mutable_companion_refuses_before_bootstrap_changes_anything(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        for directory in land.ALIAS_DIRS:
            for member in ('daemon.pid','dispatcher.lock','worker.log','.locks/port.lock','watchdog.state.json'):
                path=tools/directory/member;path.parent.mkdir(exist_ok=True);path.write_text('mutable')
                with self.subTest(directory=directory,member=member),self.assertRaisesRegex(ValueError,'mutable companion'):
                    self.bootstrap_check(fixture)
                self.assertFalse(live.is_symlink());self.assertFalse(self.deployment.exists())
                path.unlink()
                if path.parent.name=='.locks':path.parent.rmdir()
        (tools/'conductor/backlog.json').write_text('{"live":true}')
        (tools/'conductor/playbook.yaml').write_text('live: true')
        self.bootstrap_check(fixture)
        self.assertNotIn('conductor',land.ALIAS_DIRS)
        self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
        land.finish_bootstrap(self.deployment,live,{name:str(tools/name) for name in land.ALIAS_DIRS})
        self.assertFalse((tools/'conductor').is_symlink())
        (tools/'conductor/backlog.json').write_text('{"live":"updated"}')
        self.assertEqual((tools/'conductor/playbook.yaml').read_text(),'live: true')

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
        path=evidence/'private/e2e-report.json';path.write_text(json.dumps(report()))
        with patch.object(land,'check_companions'),patch.object(land.subprocess,'run',return_value=subprocess.CompletedProcess([],0)):
            with self.assertRaisesRegex(ValueError,'fresh report'):land.qualify(self.stage,evidence,{})
        self.assertFalse(path.exists())

    def test_fresh_report_hash_is_bound_into_check_row(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        path=evidence/'private/e2e-report.json'
        def run(command,**kwargs):
            if 'e2e/run.sh' in str(command):path.write_text(json.dumps(report()))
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
        owner=(SUP.parent/'units/baloot-owner-telegram.service').read_text()
        self.assertIn('ReadWritePaths=/home/khalid/work/ap3-landed/runtime ',owner)

    def test_launcher_opens_production_locks_and_logs_but_refuses_source_write(self):
        live=self.root/'live';live.symlink_to(self.deployment/'current/baloot-autopilot3')
        slot_line=next(line for line in (SUP.parent/'prep.sh').read_text().splitlines()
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
