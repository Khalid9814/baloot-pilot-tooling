"""Landing: services methods; dependencies resolve through the public entry."""


class ServicesMethods:
    def test_complete_generation_pointer_retains_old_code_and_queues_real_command(self):
        old,live=self.install()
        oldroot=self._test_api.land.verify_active(self.deployment,self.base,live)
        (self.tree/'source.py').write_text('new candidate\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new complete generation\n')
        (self.stage/'codex-tasks/devtools/helper.py').write_text('new helper\n')
        identity=self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        active=self._test_api.land.verify_active(self.deployment,head,live)
        self.assertNotEqual(active,oldroot)
        self.assertEqual((oldroot/'baloot-autopilot3/prep.sh').read_text(),'old complete generation\n')
        self.assertEqual((active/'codex-tasks/devtools/helper.py').read_text(),'new helper\n')
        self.assertEqual((self.sync/('ap3-land-'+identity+'.cmd')).read_text(),'ap3-sync\n')
        self.assertEqual(self.git('rev-parse','refs/heads/tooling'),head)
        self.assertFalse((self.deployment/'pending.json').exists())

    def test_tampered_live_bytes_and_moved_tooling_are_refused(self):
        identity,live=self.install()
        with self.assertRaisesRegex(ValueError,'tooling HEAD'):
            self._test_api.land.verify_active(self.deployment,'f'*40,live)
        file=(self.deployment/'current').resolve()/'baloot-autopilot3/prep.sh';file.chmod(0o644);file.write_text('held unlanded edit\n')
        with self.assertRaisesRegex(ValueError,'uncommitted or unverified'):
            self._test_api.land.verify_active(self.deployment,self.base,live)

    def test_failed_selftest_cannot_change_ref_or_active_generation(self):
        identity,live=self.install();before=self._test_api.os.readlink(self.deployment/'current')
        evidence=self.root/'evidence';evidence.mkdir()
        with self._test_api.patch.object(self._test_api.land,'check_companions'),self._test_api.patch.object(self._test_api.land.subprocess,'run',return_value=self._test_api.subprocess.CompletedProcess([],1)):
            with self.assertRaisesRegex(ValueError,'selftest failed rc=1'):
                self._test_api.land.qualify(self.stage,evidence,{},source_root=self.tree,trusted_base=self.base)
        self.assertEqual(self.git('rev-parse','refs/heads/tooling'),self.base)
        self.assertEqual(self._test_api.os.readlink(self.deployment/'current'),before)

    def test_source_edit_during_gate_invalidates_pass_receipts(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        (evidence/'private/e2e-report.json').write_text(self._test_api.json.dumps(self._test_api.report(self.stage)))
        def run(*args,**kwargs):
            if 'e2e/run.sh' in str(args):
                (evidence/'private/e2e-report.json').write_text(self._test_api.json.dumps(self._test_api.report(self.stage)))
            (self.stage/'codex-tasks/devtools/helper.py').write_text('edited during tests\n')
            return self._test_api.subprocess.CompletedProcess([],0)
        with self._test_api.patch.object(self._test_api.land,'check_companions'),self._test_api.patch.object(self._test_api.land.subprocess,'run',side_effect=run):
            with self.assertRaisesRegex(ValueError,'generation changed'):
                self._test_api.land.qualify(self.stage,evidence,{},source_root=self.tree,trusted_base=self.base)

    def test_packaging_script_never_creates_candidate_bytecode(self):
        sup=self.tree/'sup';sup.mkdir()
        for name in ('landing.py','code_generation.py','pr_lifecycle.py'):
            self._test_api.shutil.copy2(self._test_api.SUP/name,sup/name)
        self._test_api.shutil.copytree(self._test_api.SUP/'landing_parts',sup/'landing_parts',dirs_exist_ok=True)
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').write_text('fixture rules\n')
        self.commit()
        tools=self.root/'tools'
        for name in self._test_api.land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        env=dict(self._test_api.os.environ)
        for name in ('PYTHONPYCACHEPREFIX','PYTHONDONTWRITEBYTECODE','GIT_DIR','GIT_WORK_TREE'):
            env.pop(name,None)
        script='import runpy,sys;from pathlib import Path;sys.path.insert(0,sys.argv[1]);module=runpy.run_path(str(Path(sys.argv[1])/"landing.py"));module["copy_candidate"](*(Path(x) for x in sys.argv[2:]))'
        child=self._test_api.subprocess.run([self._test_api.sys.executable,'-c',script,str(sup),str(self.tree),str(tools),str(self.root/'assembly')],
                             env=env,capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertEqual(self.git('status','--porcelain','--untracked-files=all','--ignored'),'')
        self.assertFalse((sup/'__pycache__').exists())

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
        with self._test_api.patch.object(self._test_api.land.subprocess,'run',return_value=self._test_api.subprocess.CompletedProcess([],1,'','permission denied')):
            with self.assertRaisesRegex(ValueError,'cannot inventory user crontab'):
                self._test_api.land.verify_references(services,cron,None)

    def test_mutable_companion_refuses_before_bootstrap_changes_anything(self):
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        for directory in self._test_api.land.ALIAS_DIRS:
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
        self.assertNotIn('conductor',self._test_api.land.ALIAS_DIRS)
        self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
        self._test_api.land.finish_bootstrap(self.deployment,live,{name:str(tools/name) for name in self._test_api.land.ALIAS_DIRS})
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
        with self.assertRaises(self._test_api.land.Prerequisites) as caught:self.bootstrap_check(fixture)
        rows=caught.exception.rows
        self.assertTrue({'archive-relocation','unclassified-runtime','runtime-layout','unfenced-unit',
                         'unfenced-cron','live-tracked-change'} <= {r['class'] for r in rows})
        self.assertTrue(all(set(r)=={'class','path','why','remedy'} for r in rows))
        self.assertFalse(self.deployment.exists())
        self.assertEqual((tools/'devtools/one.bak').read_bytes(),b'backup')

    def test_reference_boundaries_and_unrelated_infrastructure(self):
        for text in ('codex-tasks/proxy-relay','codex-tasks/conductor/dispatcher.py',
                     'codex-tasks/localci-old/test','codex-tasks/devtools-other/gate.py'):
            self.assertFalse(self._test_api.land.references_tree(text),text)
        for terminator in ('', '/', ' ', '"', "'", ';', ':', '&&./baloot.sh', ')', '|tee', '>x', ',x'):
            for root in ('/home/khalid/work/baloot-autopilot3',
                         *(f'/home/khalid/work/codex-tasks/{name}' for name in (*self._test_api.land.ALIAS_DIRS,'heavy.sh'))):
                text='cat<'+root+terminator
                self.assertTrue(self._test_api.land.references_tree(text),text)
            for name in (*self._test_api.land.ALIAS_DIRS,'heavy.sh'):
                text='cd /home/khalid/work/codex-tasks; cat<'+name+terminator
                self.assertTrue(self._test_api.land.references_tree(text),text)
            for member in ('ACTIONS','backlog.json','state.json','dispatcher.lock','nested/task.state.json'):
                text='/home/khalid/work/codex-tasks/conductor/'+member+terminator
                self.assertTrue(self._test_api.land.references_tree(text),text)
            for member in ('proxy-relay','conductor/dispatcher.py'):
                text='/home/khalid/work/codex-tasks/'+member+terminator
                self.assertFalse(self._test_api.land.references_tree(text),text)
        for root in ('baloot-autopilot3','codex-tasks/devtools','codex-tasks/sknana-tools',
                     'codex-tasks/localci','codex-tasks/heavy.sh'):
            for suffix in ('-other','_other','2'):
                self.assertFalse(self._test_api.land.references_tree(root+suffix),root+suffix)
        for text in ('codex-tasks/devtools','codex-tasks/heavy.sh',
                     'baloot-autopilot3/prep.sh','codex-tasks/conductor/ACTIONS.md',
                     'codex-tasks/conductor/dispatcher.lock'):
            self.assertTrue(self._test_api.land.references_tree(text),text)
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
        with self.assertRaises(self._test_api.land.Prerequisites) as caught:self.bootstrap_check(fixture)
        self.assertIn('obsolete-write-paths',{r['class'] for r in caught.exception.rows})
