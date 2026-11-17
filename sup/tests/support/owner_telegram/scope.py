"""Telegram: scope methods; dependencies resolve through the public entry."""


class ScopeMethods:
    def test_scope_applies_through_real_prep_verifier_before_unhold(self):
        request = self.scope_request(['scripts/b.py', 'scripts/a.py'])
        def release(pr, binding):
            self.assertEqual(pr, 1726)
            self.assertEqual(binding['operation'], 'scope')
            record = self._test_api.json.loads((self.state/'owner-scope-1726').read_text())
            self.assertEqual(record, dict(operation='scope', pr=1726, repo=self._test_api.tg.REPO,
                paths=['scripts/a.py', 'scripts/b.py'], evidence_url=self.stored_question(request)['receipt']['reference']))
            self.assertTrue((self.state/'ESCALATE-1726').is_file())
            self.assertFalse((self.state/'ESCALATE-1726.handled-telegram-10').exists())
            from pr_lifecycle import release_record
            self.assertEqual(release_record(self.state, 1726)['phase'], 'prepared')
            receipts = list((self.state/'owner-grants').glob('scope-1726-*.json'))
            self.assertEqual(len(receipts), 1)  # created only by prep's real Python
            self.assertEqual(self._test_api.json.loads(receipts[0].read_text()), record)
            checkpoint = self._test_api.json.loads((self.root/'chain.tsv.checkpoint.json').read_text())
            self.assertEqual(checkpoint['head'], self._test_api.CHAIN.decode((self.root/'chain.tsv').read_text())[-1][3])
            self.assertEqual(checkpoint['echo_reference'], 'telegram message_id=71')
        with self._test_api.patch.object(self.bridge, 'unhold', side_effect=release) as unhold:
            self.deliver(self.update(request))
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual(self.stored_question(request)['application'], 'applied')
        events = [self._test_api.json.loads(line)['event'] for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertLess(events.index('recorded'), events.index('checkpoint-recorded'))
        self.assertLess(events.index('checkpoint-recorded'), events.index('scope-verified'))
        self.assertLess(events.index('scope-verified'), events.index('scope-applied'))
        self.assertTrue(any('تم تطبيق' in p['text'] for m, p in self.transport.calls if m == 'sendMessage'))

    def test_scope_refusal_records_no_grant_or_release_and_tells_owner(self):
        request = self.scope_request()
        with self._test_api.patch.object(self.bridge, 'verify_scope') as verify, self._test_api.patch.object(self.bridge, 'unhold') as unhold:
            self.deliver(self.update(request, answer='r'))
        verify.assert_not_called(); unhold.assert_not_called()
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertIn('Answer verbatim: «لا»', self.extra_blocks()[0][1])
        self.assertTrue(any('لم يُطبّق' in p['text'] for m, p in self.transport.calls if m == 'sendMessage'))

    def test_scope_duplicate_update_and_restart_do_not_reapply(self):
        request = self.scope_request(); update = self.update(request)
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as unhold:
            self.deliver(update)
            grant = (self.state/'owner-scope-1726').stat().st_mtime_ns
            sends = sum(m == 'sendMessage' for m, _ in self.transport.calls)
            self.bridge = self.make()
            self.deliver(update); self.deliver(self.update(request, 11))
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual((self.state/'owner-scope-1726').stat().st_mtime_ns, grant)
        self.assertEqual(sum(m == 'sendMessage' for m, _ in self.transport.calls), sends)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_scope_real_verification_failure_keeps_hold_logs_exact_reason_and_tells_owner(self):
        request = self.scope_request(['../secret'])
        reason = 'owner action refused: exact canonical repository-relative scope paths required'
        with self._test_api.patch.object(self.bridge, 'unhold') as unhold:
            self.deliver(self.update(request))
            self.transport.updates = []; self.bridge.poll_once()
        unhold.assert_not_called()
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertFalse(list(self.state.glob('ESCALATE-1726.handled-*')))
        self.assertFalse((self.state/'owner-grants').exists())
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertEqual(self.stored_question(request)['application'], 'failed')
        self.assertIn(reason, (self.root/'baloot-log.txt').read_text())
        audit = [self._test_api.json.loads(line) for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual([r['reason'] for r in audit if r['event'] == 'application-failed'], [reason])
        self.assertTrue(any(p['text'] == self._test_api.tg.result_message(self.stored_question(request)) and 'تعذّر تطبيقه' in p['text']
                            for m, p in self.transport.calls if m == 'sendMessage'))
        self.assertFalse(any(reason in p.get('text', '') for _, p in self.transport.calls))

    def test_scope_verification_failure_restores_previous_grant(self):
        request = self.scope_request()
        marker = self.state/'owner-scope-1726'; previous = b'{"previous":"grant"}'
        marker.write_bytes(previous)
        with self._test_api.patch.object(self.bridge, 'verify_scope', side_effect=self._test_api.tg.Refused('fixture verify refused')), \
             self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertEqual(marker.read_bytes(), previous)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_checkpoint_requires_successful_echo_then_retries_without_second_answer(self):
        request = self.scope_request()
        previous = (self.root/'chain.tsv.checkpoint.json').read_bytes()
        original = self.transport.__call__
        def fail_echo(method, payload):
            if method == 'sendMessage' and payload['text'].startswith('سطر السجل '):
                raise self._test_api.tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = fail_echo
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as unhold:
            self.deliver(self.update(request))
            self.assertEqual((self.root/'chain.tsv.checkpoint.json').read_bytes(), previous)
            self.assertTrue(self.stored_question(request)['completion_pending'])
            self.assertFalse((self.state/'owner-scope-1726').exists())
            self.assertTrue((self.state/'ESCALATE-1726').exists())
            unhold.assert_not_called()
            self.assertIn('checkpoint-failed', (self.root/'baloot-log.txt').read_text())
            self.bridge = self.make(); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(unhold.call_count, 1)
        self.assertEqual(unhold.call_args.args[0], 1726)
        self.assertEqual(unhold.call_args.args[1]['operation'], 'scope')
        self.assertEqual(len(self.extra_blocks()), 1)
        echo = self.stored_question(request)['echo']
        self.assertEqual(echo['blocks'], 15)
        head = self._test_api.CHAIN.decode((self.root/'chain.tsv').read_text())[-1][3]
        self.assertEqual(echo['head'], head)
        self.assertTrue(any(p['text'] == f"سطر السجل {self.stored_question(request)['receipt']['line']}\nعدد الكتل 15\nبصمة السلسلة {head}"
                            for m, p in self.transport.calls if m == 'sendMessage'))

    def test_echo_success_checkpoint_failure_reuses_completed_send(self):
        request = self.request()
        with self._test_api.patch.object(self.bridge, 'command', side_effect=self._test_api.tg.Refused('fixture checkpoint failure')):
            self.deliver(self.update(request))
        self.assertNotIn('checkpoint_recorded', self.stored_question(request))
        echo_sends = sum(m == 'sendMessage' for m, _ in self.transport.calls)
        self.bridge = self.make(); self.transport.updates = []; self.bridge.poll_once()
        self.assertTrue(self.stored_question(request)['checkpoint_recorded'])
        self.assertEqual(sum(m == 'sendMessage' for m, _ in self.transport.calls), echo_sends)

    def test_noncanonical_scope_and_other_forms_are_recorded_only(self):
        questions = [
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/b.py", "scripts/a.py"]?',
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726:  ["scripts/a.py"]?',
            'Add to EXPECTED_FILES for Khalid9814/baloot-platform #01726: ["scripts/a.py"]?',
            'Add to EXPECTED_FILES for other/repo #1726: ["scripts/a.py"]?',
            'Approve queue scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Approve plan scope for S1 EXPECTED_FILES: ["scripts/a.py"]?',
            'Continue repairs for Khalid9814/baloot-platform #1726 after checkpoint=5 for 2 additional rounds?',
        ]
        with self._test_api.patch.object(self.bridge, 'verify_scope') as verify, self._test_api.patch.object(self.bridge, 'unhold') as unhold:
            for n, question in enumerate(questions, 20):
                self.question = question
                request = self.bridge.ask('SCOPE-1726 '+str(n), question)
                self.deliver(self.update(request, n))
                self.assertEqual(self.stored_question(request)['application'],
                                 'failed' if question.startswith('Continue repairs for ') else 'recorded-only')
        verify.assert_not_called(); unhold.assert_not_called()
        self.assertFalse((self.state/'owner-scope-1726').exists())
        self.assertEqual(len(self.extra_blocks()), len(questions))

    def test_interrupted_release_is_not_replayed(self):
        request = self.scope_request()
        # Simulate process death after durable release intent and before result.
        def interrupted(*args):
            from pr_lifecycle import release_record, save_release
            journal = release_record(self.state, 1726); journal['phase'] = 'mutating'
            save_release(self.state, 1726, journal)
            raise KeyboardInterrupt
        with self._test_api.patch.object(self.bridge, 'unhold', side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt): self.deliver(self.update(request))
        self.assertEqual(self.stored_question(request)['application'], 'releasing')
        self.bridge = self.make()
        with self._test_api.patch.object(self.bridge, 'unhold') as unhold, self._test_api.patch.object(self.bridge, 'command', return_value='{"labels":[]}') as view:
            self.deliver(self.update(request))
        unhold.assert_not_called(); view.assert_called_once()
        self.assertEqual(self.stored_question(request)['application'], 'release-unconfirmed')
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_unhold_command_has_exact_fixed_destination(self):
        with self._test_api.patch.object(self.bridge, 'command') as command:
            self.bridge.unhold(1726)
        command.assert_called_once_with(['bash', str(self._test_api.SUP/'unhold.sh'), '1726', 'needs-fix'], timeout=240)

    def test_unhold_passes_consumed_grant_binding_to_final_release_guard(self):
        binding = dict(grant='a'*64, epoch=1, handled='ESCALATE-1726.handled-telegram-10', escalation_sha256='b'*64)
        with self._test_api.patch.object(self.bridge, 'command') as command: self.bridge.unhold(1726, binding)
        command.assert_called_once_with(['bash', str(self._test_api.SUP/'unhold.sh'), '1726', 'needs-fix',
                                        'a'*64, '1', binding['handled'], 'b'*64], timeout=240)

    def test_unhold_passes_measured_release_generation_to_final_guard(self):
        binding = dict(grant='a'*64, epoch=1, handled='ESCALATE-1726.handled-telegram-10', escalation_sha256='b'*64)
        self.bridge.operation.release_generation = 'c'*64
        try:
            with self._test_api.patch.object(self.bridge, 'command') as command: self.bridge.unhold(1726, binding)
        finally:
            del self.bridge.operation.release_generation
        command.assert_called_once_with(['bash', str(self._test_api.SUP/'unhold.sh'), '1726', 'needs-fix',
                                        'a'*64, '1', binding['handled'], 'b'*64, 'c'*64], timeout=240)

    def test_only_unhold_pre_mutation_exit_3_is_a_retryable_deferral(self):
        import subprocess
        args = ['bash', str(self._test_api.SUP/'unhold.sh'), '1726', 'needs-fix']
        for code, error in ((3, self._test_api.tg.ReleaseDeferred), (1, self._test_api.tg.Refused)):
            with self._test_api.patch.object(self._test_api.tg.subprocess, 'run', return_value=subprocess.CompletedProcess(args, code, '', 'fixture failure')):
                with self.assertRaises(error) as raised: self.bridge.command(args)
            if code == 1: self.assertNotIsInstance(raised.exception, self._test_api.tg.ReleaseDeferred)

    def test_unhold_records_exact_exit_and_stderr_in_audit_and_exception(self):
        import subprocess
        args = ['bash', str(self._test_api.SUP/'unhold.sh'), '1726', 'needs-fix']
        for code, stderr in ((3, ''), (3, 'exact revision mismatch\nsecond line\n'),
                             (1, 'GitHub outcome uncertain\n'), (0, 'diagnostic\n')):
            with self.subTest(code=code, stderr=stderr), self._test_api.patch.object(self._test_api.tg.subprocess, 'run',
                    return_value=subprocess.CompletedProcess(args, code, '', stderr)):
                if code:
                    with self.assertRaises(self._test_api.tg.Refused) as raised: self.bridge.command(args)
                    self.assertIn(f'exit_code={code}', str(raised.exception))
                    self.assertIn(stderr or '<empty>', str(raised.exception))
                else: self.bridge.command(args)
            row = self._test_api.json.loads((self.state/'owner-telegram.audit.jsonl').read_text().splitlines()[-1])
            ts = row.pop('ts')
            self.assertRegex(ts, r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$')
            self.assertEqual(row, dict(event='unhold-result', pr=1726, exit_code=code, stderr=stderr))
