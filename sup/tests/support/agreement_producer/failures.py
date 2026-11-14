"""ProducerTests: failures methods; dependencies resolve through the public entry."""


class FailuresMethods:
    def test_disagreement_escalates_both_positions_without_final(self):
        old = self.p.review
        self.p.review = lambda d,a,p:dict(old(d,a,p), verdict='disagree' if a=='Claude' else 'agree')
        out = self.produce(); self.assertEqual(out['status'], 'escalated')
        escalation = (self.state/'ESCALATE-agreement-S1').read_text()
        self.assertIn('Claude', escalation); self.assertIn('Codex', escalation)
        self.assertFalse(list(self.agreements.rglob('packet.md')))
        self.assertFalse(self.posted)
        self.produce(); self.assertEqual(len(self.launched), 2)

    def test_existing_position_is_preserved_in_a_new_round(self):
        d = self.agreements/'S1'; d.mkdir()
        sentinel = d/'codex-position.md'; sentinel.write_text('immutable old position')
        self.produce()
        self.assertTrue((self.agreements/'S1/packet.md').exists())
        self.assertTrue(any(p.read_text() == 'immutable old position'
                            for p in self.agreements.rglob('codex-position.md')))
        self.assertNotEqual(self.launched, [])

    def test_packet_leak_into_typed_inputs_or_body_is_refused(self):
        for key in ('expected_files', 'approach', 'packet'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                self._test_api.ap.build_inputs(self.slice, dict(self.evidence, **{key:'leaked'}), self.p.base,
                                self.p.owner_source, self.p.primary_source)
        self.evidence['primary_evidence'][0]['verbatim'] = 'EXPECTED_FILES: secret.ts'
        self.p.primary_source = lambda s:'EXPECTED_FILES: secret.ts'
        with self.assertRaisesRegex(ValueError, 'packet'):
            self._test_api.ap.build_inputs(self.slice, self.evidence, self.p.base,
                            self.p.owner_source, self.p.primary_source)
        self.assertFalse(self.launched)

    def test_question_and_missing_intent_escalate_without_final(self):
        for evidence in (dict(self.evidence, owner_instructions=[]),
                         dict(self.evidence, open_questions=['Which game rule?'])):
            with self.subTest(evidence=evidence):
                out = self.p.produce(self.slice, evidence, retry=True)
                self.assertEqual(out['status'], 'escalated')
                self.assertFalse(list(self.agreements.rglob('packet.md')))

    def test_unproved_position_cannot_reach_review(self):
        old = self.p.launch
        def broken(d, a):
            old(d, a)
            if a == 'Claude': (d/'claude-isolation/receipt.json').unlink()
        self.p.launch = broken
        self.assertEqual(self.produce()['status'], 'failed')
        self.assertFalse(self.reviewed); self.assertFalse(self.posted)

    def test_malformed_position_is_execution_failure_and_automatically_retried(self):
        original_launch = self.p.launch
        _, malformed = self._test_api.pa.document(self._test_api.SUP/'tests/fixtures/claude-position-prose.md')
        def launch(directory, agent):
            original_launch(directory, agent)
            if agent == 'Claude':
                meta, _ = self._test_api.pa.document(directory/'claude-position.md')
                self._test_api.doc(directory/'claude-position.md', meta, malformed)
                old = self.fixture.d
                try:
                    self.fixture.d = directory
                    self.fixture.reseal(agent)
                finally:
                    self.fixture.d = old
        self.p.launch = launch
        first = self.produce()
        self.assertEqual(first['status'], 'failed')
        self.assertIn('Claude', first['reason'])
        self.assertIn('EXPECTED_FILES header missing or not an exact list', first['reason'])
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)
        self.assertEqual(self._test_api.pa.document(self._test_api.Path(first['directory'])/'claude-position.rejected.md')[1], malformed)
        self.assertFalse((self._test_api.Path(first['directory'])/'claude-position.md').exists())
        rejected = self._test_api.Path(first['directory'])/'claude-position.rejected.md'
        self.assertEqual(rejected.stat().st_mode & 0o777, 0o444)
        saved = self._test_api.json.loads((self._test_api.Path(first['directory'])/'status.json').read_text())
        self.assertEqual(saved['rejected_answers'], {rejected.name: self._test_api.pa.sha(rejected)})
        self.assertFalse((self._test_api.Path(first['directory'])/'packet.md').exists())
        self.p.launch = original_launch
        second = self.produce()  # No manual retry flag or corrected input required.
        self.assertEqual(second['status'], 'agreed', second)
        self.assertNotEqual(first['directory'], second['directory'])
        self.assertEqual(self.launched, ['Codex', 'Claude', 'Codex', 'Claude'])
        self.assertEqual(self._test_api.pa.document(self._test_api.Path(first['directory'])/'claude-position.rejected.md')[1], malformed)
        self.assertFalse((self._test_api.Path(first['directory'])/'claude-position.md').exists())

    def test_launcher_rejection_is_hashed_but_never_used_as_position(self):
        raw = (self._test_api.SUP/'tests/fixtures/claude-position-prose.md').read_bytes()
        def launch(directory, agent):
            if agent == 'Codex':
                return self.launch(directory, agent)
            rejected = directory/'claude-position.rejected.md'
            rejected.write_bytes(raw)
            rejected.chmod(0o444)
            raise self._test_api.subprocess.CalledProcessError(1, ['position'])
        self.p.launch = launch
        out = self.produce()
        directory = self._test_api.Path(out['directory'])
        rejected = directory/'claude-position.rejected.md'
        self.assertEqual(out['status'], 'failed')
        self.assertEqual(rejected.read_bytes(), raw)
        self.assertEqual(out['rejected_answers'], {rejected.name: self._test_api.pa.sha(rejected)})
        self.assertEqual(self._test_api.json.loads((directory/'status.json').read_text()), out)
        self.assertFalse((directory/'claude-position.md').exists())
        self.assertFalse((directory/'packet.md').exists())
        self.assertFalse(self.reviewed)
        self.assertFalse(self.posted)

    def test_launcher_stderr_reaches_failed_round_and_escalation(self):
        spec = self._test_api.importlib.util.spec_from_file_location('refusal_cli', self._test_api.SUP/'agreement-producer.py')
        cli = self._test_api.importlib.util.module_from_spec(spec); spec.loader.exec_module(cli)
        reason = 'ISOLATION REFUSED: actual access escaped the declared sandbox surface'
        for number in (1, 2):
            with self.subTest(round=number):
                self.p.launch = self.launch
                self.debate_launcher(converge=99)
                launch = self.p.launch
                def refuse(directory, agent):
                    round_dir = directory.parent if directory.name in ('codex', 'claude') else directory
                    current = 2 if round_dir.name == 'round-2' else 1
                    if current == number:
                        # Use the CLI's real subprocess adapter; no model/network.
                        cli.run([self._test_api.sys.executable, '-c', 'import sys;print('+repr(reason)+',file=sys.stderr);sys.exit(125)'])
                    return launch(directory, agent)
                self.p.launch = refuse
                out = self.produce()
                directory = self._test_api.Path(out['directory'])
                self.assertEqual(out['status'], 'failed')
                self.assertIn(reason, out['reason'])
                row = out['rounds'][-1]
                self.assertEqual(row['round'], number)
                self.assertEqual(row['reason'], out['reason'])
                self.assertEqual(self._test_api.json.loads((directory/'status.json').read_text())['reason'],out['reason'])
                self.assertEqual(self._test_api.json.loads((directory/f'round-{number}/status.json').read_text())['reason'],out['reason'])
                self.assertIn(reason,(self.state/'ESCALATE-agreement-S1').read_text())
                self.assertFalse(self.reviewed)
                self.assertFalse(self.posted)

    def test_first_executable_wait_warns_after_thirty_minutes_and_resets(self):
        report = dict(result='PACKET_REQUEST', packet_requests=[dict(slice_id='S1', request='AGREEMENT')])
        self._test_api.ap.observe_wait(self.state, report, now=1000)
        self.assertFalse(self._test_api.ap.wait_alerts(self.state, now=2800))
        self.assertEqual(self._test_api.ap.wait_alerts(self.state, now=2801)['agreement-wait'][0], 'WARN')
        self._test_api.ap.observe_wait(self.state, dict(result='ADMIT', slice={'slice_id':'S0'}, packet_requests=[]), now=3000)
        self.assertFalse(self._test_api.ap.wait_alerts(self.state, now=5000))
