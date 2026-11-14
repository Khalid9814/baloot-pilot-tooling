"""RuntimeTests: runtime methods; dependencies resolve through the public entry."""


class RuntimeMethods:
    def test_enforce_cannot_fall_back(self):
        rc,state,original,launch,_=self.invoke('enforce')
        self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()
        self.assertEqual(len(list(state.glob('ESCALATE-isolation-*'))),1)
        receipt=self._test_api.json.loads(next(state.glob('isolation/*/receipt.json')).read_text())
        self.assertFalse(receipt['launcher_complete'])

    def test_ordinary_task_failure_has_no_isolation_escalation(self):
        with self._test_api.tempfile.TemporaryDirectory() as tmp:
            root=self._test_api.Path(tmp);(root/'isolation-mode').write_text('enforce')
            cfg=self._test_api.fixture_config(root)
            with self._test_api.patch.object(self._test_api.isolate,'STATE',root),self._test_api.patch.object(self._test_api.sys,'argv',['isolate.py','--','codex','exec','-C',str(root/'task'),'-']), \
                 self._test_api.patch.object(self._test_api.isolate,'configuration',return_value=cfg), \
                 self._test_api.patch.object(self._test_api.isolate,'preflight',side_effect=self._test_api.isolate.TaskFailed('ordinary task failure',7)), \
                 self._test_api.patch('subprocess.call') as original, self._test_api.patch('subprocess.Popen') as launch, \
                 self._test_api.contextlib.redirect_stderr(self._test_api.io.StringIO()):
                self.assertEqual(self._test_api.isolate.main(),7)
            self.assertFalse(list(root.glob('ESCALATE-*')))
            self.assertFalse(self._test_api.json.loads(next(root.glob('isolation/*/receipt.json')).read_text())['launcher_complete'])
            original.assert_not_called();launch.assert_not_called()

    def test_shadow_keeps_exact_original_command(self):
        rc,state,original,launch,command=self.invoke('shadow')
        self.assertEqual(rc,0);original.assert_called_once_with(command,shadow=True);launch.assert_not_called()
        receipt=self._test_api.json.loads(next(state.glob('isolation/*/receipt.json')).read_text())
        self.assertFalse(receipt['launcher_complete'])
        self.assertFalse(list(state.glob('ESCALATE-*')))

    def test_shadow_option_error_still_runs_original_once(self):
        temp=self._test_api.tempfile.TemporaryDirectory();self.addCleanup(temp.cleanup)
        root=self._test_api.Path(temp.name);(root/'isolation-mode').write_text('shadow')
        command=['codex','exec','--new-future-option','-C','/task']
        with self._test_api.patch.object(self._test_api.isolate,'STATE',root),self._test_api.patch.object(self._test_api.sys,'argv',['isolate.py','--',*command]),\
             self._test_api.patch.object(self._test_api.isolate,'guarded_popen') as original,\
             self._test_api.contextlib.redirect_stderr(self._test_api.io.StringIO()):
            original.return_value.wait.return_value=7;original.return_value.control_fd=None
            self.assertEqual(self._test_api.isolate.main(),7)
        original.assert_called_once_with(command,shadow=True)
        self.assertFalse(list(root.glob('ESCALATE-*')))

    def test_off_keeps_exact_original_command(self):
        rc,state,original,launch,command=self.invoke('off')
        self.assertEqual(rc,0);original.assert_called_once_with(command,env=self._test_api.isolate.descendant_environment());launch.assert_not_called()
        self.assertFalse((state/'isolation').exists())

    def test_invalid_mode_denies(self):
        rc,state,original,launch,_=self.invoke('enfore')
        self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()

    def test_missing_or_empty_mode_never_runs(self):
        for mode in (None,'','prove','SHADOW'):
            rc,state,original,launch,_=self.invoke(mode)
            self.assertEqual(rc,125);original.assert_not_called();launch.assert_not_called()

    def test_prove_cannot_override_missing_mode(self):
        with self._test_api.tempfile.TemporaryDirectory() as tmp, self._test_api.patch.object(self._test_api.isolate,'STATE',self._test_api.Path(tmp)), \
             self._test_api.patch.object(self._test_api.sys,'argv',['isolate.py','--prove','--','codex','exec','-C','/task','-']), \
             self._test_api.patch('subprocess.call') as original, self._test_api.patch('subprocess.Popen') as launch, \
             self._test_api.contextlib.redirect_stderr(self._test_api.io.StringIO()):
            self.assertEqual(self._test_api.isolate.main(),125)
            original.assert_not_called();launch.assert_not_called()

    def test_all_pilot_launch_sites_are_wrapped(self):
        for name in ('prep.sh','baloot.sh','autopilot.sh','sup/packet-dryrun.sh'):
            for line in (self._test_api.read_prep(self._test_api.SUP.parent/name) if name == 'prep.sh' else self._test_api.read_shell(self._test_api.SUP.parent/name)).splitlines():
                if 'codex exec' in line and not line.lstrip().startswith('#'):
                    # F050: the real dry-run launcher quotes its absolute path.
                    self.assertRegex(line,r'sup/isolate\.py[\"]? --flow ')
                    self.assertIn(' -- codex exec',line)
