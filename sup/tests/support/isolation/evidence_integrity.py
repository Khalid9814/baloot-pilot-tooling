"""EvidenceTests: evidence integrity methods; dependencies resolve through the public entry."""


class EvidenceIntegrityMethods:
    def test_private_tmpfs_and_skeleton_opens_verify(self):
        self.add_trace_line('3.100 openat(AT_FDCWD, "'+self.config['codex_home']+'/cache", O_CREAT|O_RDWR) = 3<'+self.config['codex_home']+'/cache>')
        self.add_trace_line('3.200 openat(AT_FDCWD, "/home/agent", O_DIRECTORY) = 3</home/agent>')
        self.reseal();self._test_api.verify(self.root)

    def test_missing_and_malformed_command_evidence_refuses(self):
        p=self.root/'commands.json'
        for value in [dict(version=1,agent_failed=False,commands=[dict(exit_code=True,status='completed')]),
                      dict(version=1,agent_failed=True,commands=[]),{}]:
            p.write_text(self._test_api.json.dumps(value));self.reseal()
            with self.assertRaises((ValueError,KeyError)):self._test_api.verify(self.root)
        p.unlink();self.reseal()
        with self.assertRaises(OSError):self._test_api.verify(self.root)

    def test_cli_zero_with_every_shell_command_failed_refuses(self):
        (self.root/'commands.json').write_text(self._test_api.json.dumps(dict(version=1,agent_failed=False,
            commands=[dict(exit_code=1,status='failed')]*6)))
        self.reseal()
        with self.assertRaisesRegex(ValueError,'every shell command failed'):self._test_api.verify(self.root)

    def test_mixed_success_and_failed_probes_can_verify(self):
        (self.root/'commands.json').write_text(self._test_api.json.dumps(dict(version=1,agent_failed=False,
            commands=[dict(exit_code=0,status='completed'),dict(exit_code=2,status='failed')])))
        self.reseal();self._test_api.verify(self.root)

    def test_json_command_evidence_split_frames(self):
        collector=self._test_api.isolate.CommandEvidence()
        line=self._test_api.json.dumps(dict(type='item.completed',item=dict(type='command_execution',exit_code=1,status='failed'))).encode()+b'\n'
        for byte in line:collector.feed(bytes([byte]))
        self.assertEqual(collector.finish()['commands'],[dict(exit_code=1,status='failed')])
        collector.feed(b'{')
        with self.assertRaises(ValueError):collector.finish()
        with self.assertRaises(ValueError):self._test_api.isolate.CommandEvidence().feed(b'not-json\n')

    def test_complete_run_verifies(self):self.assertEqual(self._test_api.verify(self.root)['run_id'],'test-run')

    def test_actual_forbidden_attempt_logged(self):
        events,_=self._test_api.access_events(self.root,self.config,'prove')
        candidate=[r for r in events if 'candidate-packet.md' in (r.get('path') or '')]
        self.assertEqual(len(candidate),1)
        self.assertTrue(candidate[0]['would_deny'])
        self.assertFalse(candidate[0]['opened'])

    def test_textual_mention_not_access(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 clone(child_stack=NULL, flags=SIGCHLD) = 0\n4.000 +++'))
        # Prompt/argv/echo text is never traced; only open and connect syscalls count.
        events,_=self._test_api.access_events(self.root,self.config,'prove')
        self.assertEqual(len(events),3)

    def test_truncated_raw_log_refused(self):
        self.trace.write_text(self.trace.read_text()[:-5])
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_truncated_before_seal_refused(self):
        self.trace.write_text(self.trace.read_text().split('4.000')[0])
        self.reseal()
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_later_start_marker_cannot_hide_an_open(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n4.000 +++'))
        events,_=self._test_api.access_events(self.root,self.config,'prove')
        self.assertTrue(any('candidate-packet.md' in (e.get('path') or '') for e in events))

    def test_untraced_clone_refused(self):
        self.trace.write_text(self.trace.read_text().replace('4.000 +++',
            '3.500 clone(child_stack=NULL, flags=CLONE_UNTRACED|SIGCHLD) = 0\n4.000 +++'))
        self.reseal()
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_successful_forbidden_open_refused(self):
        self.trace.write_text(self.trace.read_text().replace(
            '= -1 ENOENT (No such file)', '= 3</home/agent/elsewhere/candidate-packet.md>'))
        self.reseal()
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_missing_child_exit_refused(self):
        (self.root/'trace.124').write_text('3.000 openat(AT_FDCWD, "/tmp/x", O_RDONLY) = -1 ENOENT\n')
        self.reseal()
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_config_tamper_refused(self):
        self.config['hosts'].append('evil.test')
        (self.root/'config.json').write_text(self._test_api.json.dumps(self.config))
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_proxy_missing_complete_marker_refused(self):
        p=self.root/'proxy.jsonl';p.write_text(p.read_text().splitlines()[0]+'\n')
        self.reseal()
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_shadow_never_proves_isolation(self):
        self._test_api.seal(self.root,self.config,'test-run','shadow',0,True)
        with self.assertRaises(ValueError):self._test_api.verify(self.root)

    def test_uninventoried_evidence_refused(self):
        (self.root/'trace.999').write_text('1.000 +++ exited with 0 +++\n')
        with self.assertRaises(ValueError):self._test_api.verify(self.root)
