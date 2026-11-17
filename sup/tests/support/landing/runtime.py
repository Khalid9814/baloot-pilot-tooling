"""Landing: runtime methods; dependencies resolve through the public entry."""


class RuntimeMethods:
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
        props=properties(self._test_api.SUP.parent/'units/baloot-owner-telegram.service',translate)
        for prop in props:
            if prop.startswith('WorkingDirectory='):
                self.assertEqual(self._test_api.Path(prop.split('=',1)[1]),live)
                self.assertTrue(live.is_dir())
            if prop.startswith('ReadWritePaths='):
                for path in prop.split('=',1)[1].split():
                    self.assertTrue(self._test_api.Path(path.lstrip('-')).exists(),path)

    def test_unit_capability_conflicts_refuse_before_any_gate_execution(self):
        units=self.stage/'baloot-autopilot3/units'
        conflicts=('PrivateTmp=yes','ProtectSystem=strict','ProtectHome=read-only',
                   'ReadWritePaths=/tmp','ReadOnlyPaths=/home','BindReadOnlyPaths=/etc',
                   'TemporaryFileSystem=/tmp','PrivateUsers=yes','PrivateMounts=yes',
                   'RestrictNamespaces=~user','SystemCallFilter=~@mount',
                   'CapabilityBoundingSet=','RootDirectory=/tmp','PrivateNetwork=yes',
                   'ExecStartPre=/bin/true')
        for unit in self._test_api.land.FENCED_UNITS:
            path=units/(unit+'.service');original=path.read_text()
            for prop in conflicts:
                with self.subTest(unit=unit,property=prop):
                    path.write_text(original+'\n[Service]\n'+prop+'\n')
                    with self._test_api.patch.object(self._test_api.land,'check_companions') as imports,self._test_api.patch.object(self._test_api.land.subprocess,'run') as execute:
                        with self.assertRaisesRegex(ValueError,'launcher capability conflict'):
                            self._test_api.land.qualify(self.stage,self.root/'unused',{},source_root=self.tree,trusted_base=self.base)
                        imports.assert_not_called();execute.assert_not_called()
            path.write_text(original)
        self._test_api.land.check_unit_launchers(units)
        for prop in ('NoNewPrivileges=yes','UMask=0077'):
            owner=units/'baloot-owner-telegram.service';original=owner.read_text()
            owner.write_text(original.replace(prop,prop.split('=')[0]+'=no'))
            with self.assertRaisesRegex(ValueError,'owner launcher requires'):self._test_api.land.check_unit_launchers(units)
            owner.write_text(original)
        fixture=self.bootstrap_fixture();live,tools,services,cron,user=fixture
        drop=services/'baloot-owner-telegram.service.d';drop.mkdir()
        (drop/'sandbox.conf').write_text('[Service]\nPrivateTmp=yes\n')
        with self.assertRaisesRegex(ValueError,'launcher-capability'):self.bootstrap_check(fixture)

    def test_smoke_preserves_all_reviewed_properties_and_entry_arguments(self):
        from systemd_landing_smoke import properties,launcher_command
        for unit,entry in zip(self._test_api.land.FENCED_UNITS,self._test_api.land.SERVICE_ENTRIES):
            path=self._test_api.SUP.parent/'units'/(unit+'.service')
            props=self._test_api.land.service_properties(path.read_text())
            self.assertEqual(properties(path,lambda v:v),[k+'='+v for k,v in props
                if not k.startswith('Exec') and k not in ('Restart','RestartSec')])
            argv=launcher_command(path,lambda v:v,self,self.root/'live')
            expected=self._test_api.shlex.split(next(v for k,v in props if k=='ExecStart'))
            self.assertEqual(argv[:3],expected[:3]);self.assertEqual(argv[9:],[v.replace('%i','1') for v in expected[3:]])
        owner=self._test_api.SUP.parent/'units/baloot-owner-telegram.service'
        self.assertEqual(launcher_command(owner,lambda v:v,self,self.root/'live')[-2:],['sup/owner_telegram.py','poll'])
        self.assertIn('NoNewPrivileges=yes',properties(owner,lambda v:v))
        self.assertIn('UMask=0077',properties(owner,lambda v:v))
        with self.assertRaises(Exception):self._test_api.land.service_properties('[Service]\nPrivateTmp=yes\nPrivateTmp=no\n')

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
                 '--setenv','AP3_SMOKE_GUARDS',self._test_api.json.dumps(guards),'--',self._test_api.sys.executable,'-B',str(live/'sup/run-landed.py'),
                 '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
                 '--live',str(live),'sup/owner_telegram.py','poll']
        child=self._test_api.subprocess.run(command,capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stdout+child.stderr)
        self.assertIn('PASS launcher',child.stdout)
        self.assertEqual((outside/'marker').read_text(),'host marker')
        self.assertEqual((self.deployment/'owner-marker').read_text(),'host marker')
        # The same hardened entry still refuses a foreign tooling generation.
        (self.tree/'source.py').write_text('new tooling commit');self.commit()
        self.git('update-ref','refs/heads/tooling',self.git('rev-parse','HEAD'))
        denied=self._test_api.subprocess.run(command,capture_output=True,text=True,timeout=15)
        self.assertNotEqual(denied.returncode,0);self.assertIn('tooling HEAD',denied.stderr)
        self.git('update-ref','refs/heads/tooling',self.base)
        (self.deployment/'receipts'/(identity+'.json')).write_text('{}')
        denied=self._test_api.subprocess.run(command,capture_output=True,text=True,timeout=15)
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
        for path in (runtime,tools,*(self.deployment/'bootstrap-companions'/n for n in self._test_api.land.COMPANION_RUNTIME)):
            outer+=['--bind',str(path),str(path)]
        for entry in self._test_api.land.ENTRIES:
            with self.subTest(entry=entry):
                child=self._test_api.subprocess.run(outer+['--',self._test_api.sys.executable,'-B',str(live/'sup/run-landed.py'),
                    '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
                    '--live',str(live),entry],capture_output=True,text=True,timeout=15)
                self.assertEqual(child.returncode,0,child.stdout+child.stderr)
                self.assertIn('PASS launcher',child.stdout)
        self.assertEqual(retained.read_text(),'retained job');self.assertEqual(retained.stat().st_ino,inode)
        for name in RUNTIME_PROBES:
            path=runtime/self._test_api.Path(name).with_name(self._test_api.Path(name).name+'.renamed')
            self.assertEqual(path.read_text(),'runtime',name)
        self.assertEqual((tools/'localci-reports/probe').read_text(),'runtime')
        self.assertEqual(self._test_api.land.inventory(self.deployment/'current'),self._test_api.receipt(self.stage)['manifest'])

    def test_fresh_review_runtime_does_not_inherit_sealed_modes_or_pin_job_state(self):
        from systemd_landing_smoke import prepare_fixture
        identity,live,tools=prepare_fixture(self)
        review=self.deployment/'runtime/autoreview'
        self._test_api.shutil.rmtree(review)
        child=self._test_api.subprocess.run([self._test_api.sys.executable,'-B',str(live/'sup/run-landed.py'),
            '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
            '--live',str(live),'governor.py'],capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,0,child.stderr)
        self.assertTrue(review.stat().st_mode & 0o200)
        for name in ('done/x','logs/x','fullcheck/x','attempts/x','failed/x','cloud/results/x',
                     'cloud/passpending-x','cloud/dispatch.log','cloud/.policy.x/source.md'):
            self.assertTrue(self._test_api.land.pilot_runtime_member('autoreview/'+name),name)
        for name in ('MODE','cloud/system.md','cloud/pool'):
            self.assertFalse(self._test_api.land.pilot_runtime_member('autoreview/'+name),name)

    def test_copy_candidate_excludes_host_local_jobs_but_keeps_review_policy(self):
        for name in ('autoreview/done/job','autoreview/cloud/results/job.json','autoreview/autoreview.log',
                     'autoreview/cloud/.policy.x/source.md','autoreview/.scan.lock','tracker.log'):
            path=self.tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('host state')
        for name in ('autoreview/MODE','autoreview/cloud/system.md','autoreview/cloud/pool'):
            path=self.tree/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('policy')
        tools=self.root/'tools'
        for name in self._test_api.land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        assembled=self._test_api.land.copy_candidate(self.tree,tools,self.root/'assembled')
        self.assertFalse((assembled/'autoreview/done/job').exists())
        self.assertFalse((assembled/'autoreview/cloud/results/job.json').exists())
        self.assertFalse((assembled/'autoreview/cloud/.policy.x/source.md').exists())
        self.assertFalse((assembled/'autoreview/.scan.lock').exists())
        self.assertFalse((assembled/'autoreview/autoreview.log').exists())
        self.assertEqual((assembled/'tracker.log').read_text(),'')
        self.assertEqual((assembled/'autoreview/cloud/system.md').read_text(),'policy')
        self.assertEqual((assembled/'autoreview/cloud/pool').read_text(),'policy')

    def test_landed_stack_writer_proposes_policy_update_in_runtime(self):
        from systemd_landing_smoke import prepare_fixture
        _,live,_=prepare_fixture(self)
        actual_stage=self.root/'actual-stage'
        self._test_api.shutil.copytree(self.stage,actual_stage)
        source=self._test_api.SUP.parent/'tracker-merge.sh';source_before=source.read_bytes()
        installed=actual_stage/'baloot-autopilot3/tracker-merge.sh'
        self._test_api.shutil.copy2(source,installed)
        self._test_api.shutil.copy2(self._test_api.SUP/'landed_entry.py',
                                    actual_stage/'baloot-autopilot3/sup/landed_entry.py')
        self._test_api.land.activate(actual_stage,self._test_api.receipt(actual_stage),self.deployment,
            self.tree,self.base,self.base,sync_queue=self.sync)
        child=self._test_api.subprocess.run([self._test_api.sys.executable,'-B',str(live/'sup/run-landed.py'),
            '--deployment',str(self.deployment),'--tooling',str(self.tree/'.git'),
            '--live',str(live),'tracker-merge.sh','9876'],capture_output=True,text=True,timeout=30)
        self.assertEqual(child.returncode,0,child.stdout+child.stderr)
        runtime=self.deployment/'runtime'
        self.assertIn('historical i1476 tracker evidence collector is not bundled',
                      (runtime/'baloot-log.txt').read_text())
        self.assertTrue((runtime/'baloot-state/tracker').is_dir())
        self.assertTrue((runtime/'.tracker.lock').is_file())
        self.assertEqual(source.read_bytes(),source_before)
        self.assertEqual(installed.read_bytes(),source_before)

    def test_watchdog_manager_jobs_reenter_launcher_and_keep_budgets(self):
        # Execute the actual scheduler function. The captured command is the
        # manager boundary; a direct script there loses the parent's mounts.
        text=(self._test_api.SUP.parent/'watchdog.sh').read_text()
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
        child=self._test_api.subprocess.run(['bash','-c',script],env=dict(self._test_api.os.environ,TEST_PILOT=str(launch.parent.parent),CAPTURE=str(capture)),capture_output=True,text=True,timeout=10)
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
            source=(self._test_api.SUP.parent/name).read_text()
            for line in source.splitlines():
                if 'systemd-run' in line and any(p in line for p in ('clean-runs.sh','tracker-merge.sh','wake-supervisor.sh')):
                    self.assertIn('run-landed.py',line,(name,line))
        for entry in self._test_api.land.HELPER_ENTRIES:
            self.assertIn(entry,self._test_api.land.ENTRIES)
            self.assertTrue(self._test_api.land.fenced_command('/usr/bin/python3 -B /home/khalid/work/baloot-autopilot3/sup/run-landed.py '+entry))
