"""Landing: reports methods; dependencies resolve through the public entry."""


class ReportsMethods:
    def test_companion_smoke_uses_trusted_launcher_and_scrubs_python_paths(self):
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        sup = self.stage / 'baloot-autopilot3/sup'
        (self.stage / 'codex-tasks/devtools/helper.py').write_text('# valid fixture companion\n')
        self._test_api.shutil.copy2(self._test_api.SUP / 'test-network-filter.py', sup)
        marker = self.root / 'candidate-launcher-ran'
        (sup / 'test-isolated.sh').write_text(
            '#!/bin/sh\nprintf ran > ' + self._test_api.shlex.quote(str(marker)) + '\nexit 97\n'
        )
        calls = []

        def run(command, **kwargs):
            if command[0] == 'bash':
                calls.append((command, kwargs['env']))
            return self._test_api.subprocess.CompletedProcess(command, 0)

        with self._test_api.patch.dict(
            self._test_api.os.environ,
            {'PYTHONPATH': '/untrusted/pythonpath', 'PYTHONHOME': '/untrusted/pythonhome'},
        ), self._test_api.patch.object(
            self._test_api.subprocess, 'run', side_effect=run
        ), self._test_api.patch.object(
            self._test_api.land, 'isolated_host_inputs', return_value={}
        ):
            self._test_api.land.check_companions(self.stage)

        trusted = self._test_api.SUP / 'test-isolated.sh'
        self.assertGreaterEqual(len(calls), 2)
        for command, env in calls:
            self.assertEqual(command[1], str(trusted))
            self.assertNotIn('PYTHONPATH', env)
            self.assertNotIn('PYTHONHOME', env)
        self.assertFalse(marker.exists())

    def test_companion_smoke_refuses_missing_external_dependency(self):
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        calls = []

        def run(command, **kwargs):
            calls.append(command)
            missing = command[-1] == 'yaml'
            return self._test_api.subprocess.CompletedProcess(command, int(missing))

        with self._test_api.patch.object(
            self._test_api.subprocess, 'run', side_effect=run
        ):
            with self.assertRaisesRegex(ValueError, 'external dependency unavailable: yaml'):
                self._test_api.land._landing_assembly.check_companion_bundle(
                    self.stage,
                    members=self._test_api.land._landing_assembly.TOOLING_CLOSURE,
                )
        self.assertEqual([command[-1] for command in calls], ['yaml'])

    def test_reused_evidence_cannot_authorize_missing_fresh_e2e_report(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        path=evidence/'private/e2e-report.json';path.write_text(self._test_api.json.dumps(self._test_api.report(self.stage)))
        with self._test_api.patch.object(self._test_api.land,'check_companions'),self._test_api.patch.object(self._test_api.land.subprocess,'run',return_value=self._test_api.subprocess.CompletedProcess([],0)):
            with self.assertRaisesRegex(ValueError,'fresh report'):self._test_api.land.qualify(self.stage,evidence,{},source_root=self.tree,trusted_base=self.base)
        self.assertFalse(path.exists())

    def test_fresh_report_hash_is_bound_into_check_row(self):
        evidence=self.root/'evidence';(evidence/'private').mkdir(parents=True)
        path=evidence/'private/e2e-report.json'
        def run(command,**kwargs):
            if 'e2e/run.sh' in str(command):path.write_text(self._test_api.json.dumps(self._test_api.report(self.stage)))
            return self._test_api.subprocess.CompletedProcess([],0)
        with self._test_api.patch.object(self._test_api.land,'check_companions'),self._test_api.patch.object(self._test_api.land.subprocess,'run',side_effect=run):
            qualified=self._test_api.land.qualify(self.stage,evidence,{},source_root=self.tree,trusted_base=self.base)
        check=next(row for row in qualified['checks'] if row['name']=='e2e')
        self.assertEqual(check['report_file_sha256'],self._test_api.land.digest(path.read_bytes()))
        self.assertEqual(check['report_sha256'],self._test_api.land.digest(self._test_api.land.encoded(qualified['e2e'])))

    def test_launcher_resolves_before_import_during_pointer_race(self):
        # argparse import switches current after Python read the old launcher.
        # Re-exec must import landing next to the resolved new launcher.
        root=self.root/'race';root.mkdir();old=root/'old';new=root/'new'
        for directory,label in ((old,'old'),(new,'new')):
            directory.mkdir();self._test_api.shutil.copy2(self._test_api.SUP/'run-landed.py',directory/'run-landed.py')
            (directory/'landing.py').write_text('print('+repr(label+' imports')+',flush=True)\nraise SystemExit(23)\n')
        pointer=root/'current';pointer.symlink_to(old)
        hook=root/'hook';hook.mkdir()
        (hook/'argparse.py').write_text('from pathlib import Path\np=Path('+repr(str(pointer))+')\np.unlink();p.symlink_to('+repr(str(new))+')\n')
        env=dict(self._test_api.os.environ,PYTHONPATH=str(hook),PYTHONDONTWRITEBYTECODE='1')
        child=self._test_api.subprocess.run([self._test_api.sys.executable,'-B',str(pointer/'run-landed.py')],env=env,capture_output=True,text=True)
        self.assertEqual(child.returncode,23,child.stderr)
        self.assertEqual(child.stdout,'new imports\n')

    def test_companion_snapshot_keeps_yaml_powershell_text_and_extensionless_inputs(self):
        tools=self.root/'tools'
        for name in self._test_api.land.COMPANION_DIRS:(tools/name).mkdir(parents=True)
        members=('conductor/playbook.yaml','sknana-tools/dc-watch.ps1',
                 'sknana-tools/FILES.txt','sknana-tools/kw-egress-inputs/config')
        for name in members:
            path=tools/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('required input\n')
        (tools/'conductor/daemon.pid').write_text('123')
        (self.tree/'rules').mkdir();(self.tree/'rules/standing-lessons.md').touch();self.commit()
        dest=self.root/'snapshot';self._test_api.land.copy_candidate(self.tree,tools,dest)
        for name in members:self.assertEqual((dest/'codex-tasks'/name).read_text(),'required input\n')
        self.assertFalse((dest/'codex-tasks/conductor/daemon.pid').exists())

    def test_installed_launcher_refuses_pointer_change_after_stable_import(self):
        self._test_api.shutil.copy2(self._test_api.SUP/'run-landed.py',self.stage/'baloot-autopilot3/sup/run-landed.py')
        self._test_api.shutil.copy2(self._test_api.SUP/'landing.py',self.stage/'baloot-autopilot3/sup/landing.py')
        self._test_api.shutil.copytree(self._test_api.SUP/'landing_parts',self.stage/'baloot-autopilot3/sup/landing_parts')
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        old,live=self.install();oldlauncher=self.deployment/'generations'/old/'baloot-autopilot3/sup/run-landed.py'
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new generation\n')
        self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,self.base,sync_queue=self.sync)
        child=self._test_api.subprocess.run([self._test_api.sys.executable,'-B',str(oldlauncher),'--deployment',str(self.deployment),
                              '--tooling',str(self.tree/'.git'),'--live',str(live),'baloot.sh'],
                             capture_output=True,text=True,timeout=15)
        self.assertEqual(child.returncode,1,child.stderr)
        self.assertIn('generation switched during launcher start',child.stderr)

    def test_active_receipt_cannot_substitute_e2e_report_after_check(self):
        identity,live=self.install();path=self.deployment/'receipts'/(identity+'.json')
        row=self._test_api.json.loads(path.read_text());row['e2e']['seconds']=2;self._test_api.land.save(path,row)
        with self.assertRaisesRegex(ValueError,'E2E report differs from check hash'):
            self._test_api.land.verify_active(self.deployment,self.base,live)

    def test_no_missing_duplicated_or_unexpected_seam_can_pass(self):
        for mutate in ('missing','duplicate','failed','new-expected','no-artifact'):
            r=self._test_api.report()
            if mutate=='missing':r['seams'].pop()
            elif mutate=='duplicate':r['seams'][-1]=r['seams'][0]
            elif mutate=='failed':r['seams'][0]['status']='FAIL'
            elif mutate=='new-expected':r['seams'][0].update(status='EXPECTED_FAIL',finding='unreviewed')
            else:r['seams'][0]['artifacts']=[]
            with self.subTest(mutate=mutate),self.assertRaises(ValueError):self._test_api.land.validate_report(r,{})

    def test_expected_fail_ceiling_cannot_grow(self):
        path=self.tree/'sup/tests/e2e/expected-failures.json';path.parent.mkdir(parents=True)
        path.write_text(self._test_api.json.dumps(self._test_api.land.BOOTSTRAP_EXPECTED))
        self.assertEqual(self._test_api.land.expected_policy(self.tree,self.base),self._test_api.land.BOOTSTRAP_EXPECTED)
        path.write_text(self._test_api.json.dumps(dict(self._test_api.land.BOOTSTRAP_EXPECTED,regression='A6-NEW')))
        with self.assertRaisesRegex(ValueError,'grew'):self._test_api.land.expected_policy(self.tree,self.base)

    def test_interruption_after_ref_cas_refuses_execution_and_reconciles_once(self):
        old,live=self.install()
        (self.tree/'source.py').write_text('new\n');self.commit();head=self.git('rev-parse','HEAD')
        (self.stage/'baloot-autopilot3/prep.sh').write_text('new\n')
        original=self._test_api.land.os.replace
        def interrupted(source,target):
            if self._test_api.Path(target)==self.deployment/'current':raise OSError('injected interruption')
            return original(source,target)
        with self._test_api.patch.object(self._test_api.land.os,'replace',side_effect=interrupted):
            with self.assertRaisesRegex(OSError,'interruption'):
                self._test_api.land.activate(self.stage,self._test_api.receipt(self.stage),self.deployment,self.tree,self.base,head,sync_queue=self.sync)
        with self.assertRaisesRegex(ValueError,'interrupted landing'):self._test_api.land.verify_active(self.deployment,head,live)
        self.assertTrue(self._test_api.land.recover_pending(self.deployment,self.tree,head,live))
        self._test_api.land.verify_active(self.deployment,head,live)
        self.assertEqual(len(list(self.sync.glob('*.cmd'))),2)

    def test_bootstrap_exchange_is_atomic_and_preserves_runtime(self):
        live=self.root/'legacy';live.mkdir();(live/'baloot-state').mkdir();(live/'baloot-state/evidence').write_text('retained\n')
        (live/'.prep-23.lock').write_text('existing slot lock\n')
        self.deployment.mkdir();(self.deployment/'current').symlink_to(self.stage)
        self._test_api.land.finish_bootstrap(self.deployment,live)
        self.assertTrue(live.is_symlink())
        self.assertEqual(live.resolve(),self.stage/'baloot-autopilot3')
        self.assertEqual((self.deployment/'runtime/baloot-state/evidence').read_text(),'retained\n')
        self.assertEqual((self.deployment/'runtime/.prep-23.lock').read_text(),'existing slot lock\n')
        self._test_api.land.finish_bootstrap(self.deployment,live)  # restart is idempotent

    def test_every_declared_companion_missing_is_refused_before_imports(self):
        def replace_closure_declaration(source, declaration):
            start = source.index('TOOLING_CLOSURE = (')
            end = source.index('\n\n\nclass _CompanionBundle:', start)
            return source[:start] + declaration + source[end:]

        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        tools=self.stage/'codex-tasks/devtools'
        for name in self._test_api.land.REQUIRED:(tools/name).write_text('')
        for name in self._test_api.land.REQUIRED:
            path=tools/name;path.unlink()
            with self.subTest(name=name),self.assertRaisesRegex(ValueError,'missing devtools companion: '+name.replace('.','\\.')):
                self._test_api.land.check_companions(self.stage)
            path.write_text('')
        member = self._test_api.land._landing_assembly.TOOLING_CLOSURE[1]
        path = self.stage / member
        member_bytes = path.read_bytes()
        path.unlink()
        with self.assertRaisesRegex(ValueError, 'tooling dependency closure missing'):
            self._test_api.land._landing_assembly.check_companion_bundle(
                self.stage,
                members=self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            )
        path.symlink_to(self._test_api.SUP.parent / 'companion' / member.removeprefix('codex-tasks/'))
        with self.assertRaisesRegex(ValueError, 'tooling dependency closure invalid type'):
            self._test_api.land._landing_assembly.check_companion_bundle(
                self.stage,
                members=self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            )
        path.unlink()
        path.write_bytes(member_bytes)
        assembly = self.stage / 'baloot-autopilot3/sup/landing_parts/assembly.py'
        original = assembly.read_text()
        cases = (
            ('missing', replace_closure_declaration(original, 'NOT_THE_CLOSURE = ()'), 'declaration missing'),
            ('duplicate', original + '\nTOOLING_CLOSURE = ()\n', 'declaration duplicated'),
            ('invalid', replace_closure_declaration(original, 'TOOLING_CLOSURE = 42'), 'declaration invalid'),
        )
        for label, source, refusal in cases:
            with self.subTest(label=label):
                assembly.write_text(source)
                with self.assertRaisesRegex(ValueError, refusal):
                    self._test_api.land.check_companions(self.stage)
        trusted = self._test_api.land._landing_assembly.TOOLING_CLOSURE
        (tools / 'extra.py').write_text('')
        declarations = (
            (trusted[:-1], 'differs from trusted closure'),
            ((*trusted, 'codex-tasks/devtools/extra.py'), 'differs from trusted closure'),
            ((*trusted[:-1], '../x'), 'invalid path'),
            ((*trusted[:-1], '/absolute/member'), 'invalid path'),
        )
        for members, refusal in declarations:
            with self.subTest(member=members[-1]):
                assembly.write_text(replace_closure_declaration(
                    original, 'TOOLING_CLOSURE = ' + repr(members)
                ))
                with self.assertRaisesRegex(ValueError, refusal):
                    self._test_api.land.check_companions(self.stage)
        assembly.write_text(original)
        (tools / 'syntax_error.py').write_text('def broken(:\n    pass\n')
        with self._test_api.patch.object(self._test_api.land._landing_assembly, 'check_companion_bundle'):
            with self.assertRaisesRegex(
                ValueError,
                r'candidate companion syntax error: syntax_error.py:1: invalid syntax',
            ):
                self._test_api.land.check_companions(self.stage)
        (tools / 'syntax_error.py').unlink()
        (tools / 'unavailable.py').write_text('import pilot_missing_closure_probe\n')
        with self._test_api.patch.object(self._test_api.land._landing_assembly, 'check_companion_bundle'):
            with self.assertRaisesRegex(ValueError, 'missing import pilot_missing_closure_probe'):
                self._test_api.land.check_companions(self.stage)
        (tools / 'unavailable.py').unlink()
        (tools / 'gate_speed.py').write_text('def client_or_docs_only():\n    return True\n')
        sup = self.stage / 'baloot-autopilot3/sup'
        for name in ('test-isolated.sh', 'test-network-filter.py'):
            self._test_api.shutil.copy2(self._test_api.SUP / name, sup / name)
        with self.assertRaisesRegex(ValueError, 'tooling API contract failed: gate_speed.area_skip'):
            self._test_api.land.check_companions(self.stage)
        required = tools / self._test_api.land.REQUIRED[0]
        required.unlink()
        with self._test_api.patch.object(
            self._test_api.land._landing_assembly,
            'check_companion_bundle',
        ) as check:
            with self.assertRaisesRegex(ValueError, 'missing devtools companion'):
                self._test_api.land.check_companions(self.stage)
            check.assert_not_called()

    def test_candidate_import_cannot_write_outside_private_test_state(self):
        from sup.tests.support.landing.bundle_fixture import populate_complete_landing_bundle
        populate_complete_landing_bundle(
            self.stage,
            self._test_api.SUP,
            self._test_api.SUP.parent / 'companion',
            self._test_api.land.REQUIRED,
            self._test_api.land._landing_assembly.TOOLING_CLOSURE,
            self._test_api.shutil.copy2,
        )
        tools=self.stage/'codex-tasks/devtools'
        (tools/'helper.py').write_text('# valid fixture companion\n')
        marker=self.stage/'baloot-autopilot3/UNLANDED-WRITE'
        (tools/'gate.py').write_text('from pathlib import Path\nPath('+repr(str(marker))+').write_text("unsafe import")\n')
        self._test_api.shutil.copy2(self._test_api.SUP/'test-isolated.sh',self.stage/'baloot-autopilot3/sup/test-isolated.sh')
        self._test_api.shutil.copy2(self._test_api.SUP/'test-network-filter.py',self.stage/'baloot-autopilot3/sup/test-network-filter.py')
        with self.assertRaisesRegex(ValueError,'Read-only file system'):
            self._test_api.land.check_companions(self.stage)
        self.assertFalse(marker.exists())

    def test_health_reports_generation_mismatch(self):
        import health_invariants as health
        identity,live=self.install()
        with self._test_api.patch.object(health.subprocess,'check_output',return_value='f'*40+'\n'):
            self.assertEqual(health.landed_alerts(self.deployment,self.tree/'.git',live)['landed-generation'][0],'CRIT')

    def test_frozen_evidence_identity_needs_no_git_checkout_and_matches_installed_modes(self):
        import primary_evidence
        from code_generation import source_generation
        self._test_api.land.seal_candidate_identity(self.stage,self.base)
        row=self._test_api.json.loads((self.stage/'generation.json').read_text())
        with self._test_api.patch.object(primary_evidence,'__file__',str(self.stage/'baloot-autopilot3/sup/primary_evidence.py')):
            self.assertEqual(primary_evidence.tooling_generation(),row['generation'])
        for path in self.stage.rglob('*'):
            if path.is_file():path.chmod(path.stat().st_mode & ~0o222)
        self.assertEqual(source_generation(self.stage,commit=self.base)['generation'],row['generation'])

    def test_explicit_candidate_roots_keep_the_wire_identity_after_relocation(self):
        from code_generation import source_generation
        pilot=self.root/'candidate';tasks=self.root/'companions'
        self._test_api.shutil.copytree(self.stage/'baloot-autopilot3',pilot)
        self._test_api.shutil.copytree(self.stage/'codex-tasks',tasks)
        expected=source_generation(self.stage,commit=self.base)
        self.assertEqual(source_generation(self.root,pilot=pilot,tasks=tasks,commit=self.base),expected)

    def test_production_root_lock_declarations_have_runtime_mounts(self):
        found=set()
        for name in ('baloot.sh','prep.sh','watchdog.sh','heavy.sh','gate.sh',
                     'tracker-merge.sh','sup/main-baseline.sh'):
            found.update(self._test_api.re.findall(r'\$(?:A|D)/(\.[A-Za-z0-9][A-Za-z0-9.-]*\.lock(?:\.\d+)?)',
                                   (self._test_api.SUP.parent/name).read_text()))
        self.assertTrue(found)
        self.assertFalse(found-set(self._test_api.land.RUNTIME_FILES),found-set(self._test_api.land.RUNTIME_FILES))
        self.assertIn('sup/.ci-feedback-seen',self._test_api.land.RUNTIME_FILES)
        self.assertIn('SEEN=$D/sup/.ci-feedback-seen',(self._test_api.SUP/'ci-feedback.sh').read_text())
        self._test_api.land.check_unit_launchers(self._test_api.SUP.parent/'units')
