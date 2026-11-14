"""Telegram: retry deadlines methods; dependencies resolve through the public entry."""


class RetryDeadlinesMethods:
    def test_deadline_retries_exhausted_grant_once_and_notifies_success_once(self):
        r = self.exhaust_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        receipt = next((self.state/'owner-grants').iterdir()).read_bytes()
        self.generation.return_value = 'b'*64
        calls = len(self.transport.calls)
        deadline = self.stored_question(r)['release_retry_after']
        with self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=deadline), self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            for _ in range(4): self.bridge = self.make(); self.bridge.poll_once()
        self.assert_continue_release(release)
        q = self.stored_question(r)
        self.assertEqual((q['application'], q['release_attempts'], q['release_generation']), ('applied', 1, 'b'*64))
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(next((self.state/'owner-grants').iterdir()).read_bytes(), receipt)
        self.assertEqual(len(self.extra_blocks()), 1)
        notices = [p for m,p in self.transport.calls[calls:] if m == 'sendMessage']
        self.assertEqual([p['text'] for p in notices], [self._test_api.tg.result_message(q)])
        rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        attempts = [row for row in rows if row['event'] == 'release-attempt']
        self.assertEqual([(row['generation'], row['attempt']) for row in attempts],
                         [('a'*64, 1), ('a'*64, 2), ('a'*64, 3), ('b'*64, 1)])
        self.assertEqual(sum(row['event'] == 'result-notified' and row['application'] == 'applied' for row in rows), 1)

    def test_scheduled_exhaustion_deduplicates_notice_and_code_churn_cannot_renew(self):
        r = self.exhaust_continue()
        self.generation.return_value = 'b'*64
        calls = len(self.transport.calls)
        reason = 'unhold.sh exit_code=3; stderr=PR #1726 has a worker/claim; release refused\n'
        deadline = self.stored_question(r)['release_retry_after']
        with self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=deadline), \
                self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=self._test_api.tg.ReleaseDeferred(reason)) as release:
            for _ in range(6): self.bridge = self.make(); self.bridge.poll_once()
            self.assertEqual(release.call_count, 3)
            self.generation.return_value = 'a'*64
            self.bridge.poll_once()
            self.assertEqual(release.call_count, 3)
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        notices = [p for m,p in self.transport.calls[calls:] if m == 'sendMessage']
        self.assertEqual(notices, [])
        self.assertIn(reason, q['release_error'])
        self.assertIn('رمز الخروج: 3', self._test_api.tg.result_message(q))
        self.assertNotIn(reason, self._test_api.tg.result_message(q))
        rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(sum(row['event'] == 'release-exhausted' for row in rows), 1)

    def test_exit_1_never_retried_after_new_generation(self):
        import subprocess
        r = self.defer_continue()
        run = subprocess.run
        def command(args, **kwargs):
            if args[:2] == ['bash', str(self._test_api.SUP/'unhold.sh')]:
                return subprocess.CompletedProcess(args, 1, '', 'label mutation outcome uncertain')
            return run(args, **kwargs)
        with self._test_api.patch.object(self._test_api.tg.subprocess, 'run', side_effect=command): self.bridge.poll_once()
        self.assertEqual(self.stored_question(r)['application'], 'failed')
        self.generation.return_value = 'b'*64
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release, self._test_api.patch.object(self._test_api.tg.Bridge, 'command', return_value='{"labels":[]}') as view:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called(); self.assertEqual(view.call_count, 1)  # persisted readback backoff
        self.assertEqual(self.stored_question(r)['application'], 'release-unconfirmed')
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_legacy_exhausted_L3000_parks_without_generation_based_renewal(self):
        r = self.exhaust_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        for key in ('release_generation', 'release_generations', 'release_exit_code', 'release_retry_after'): q.pop(key)
        q['release_error'] = 'sync exact snapshot refused: expected_generation='+('a'*64)+'; release deferred'
        self.bridge.save(data)
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.bridge.poll_once()
            release.assert_not_called()
            self.generation.return_value = 'b'*64
            self.bridge.poll_once()
            release.assert_not_called()
            deadline = self.stored_question(r)['release_retry_after']
            with self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=deadline): self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['release_attempts'], 1)

    def test_exhausted_backfill_retries_on_deadline(self):
        r = self.exhaust_continue(); data = self.bridge.load()
        q = data['questions'].pop(r['id']); q.pop('message_id')
        data['continue_backfills'] = {q['receipt']['reference']: q}; self.bridge.save(data)
        self.generation.return_value = 'b'*64
        with self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=q['release_retry_after']), \
                self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.bridge.load()['continue_backfills'][q['receipt']['reference']]['application'], 'applied')

    def test_retry_deadline_refuses_changed_exhausted_binding(self):
        for change in ('incident', 'epoch', 'receipt', 'stop', 'handled'):
            with self.subTest(change=change):
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    r = fixture.exhaust_continue()
                    if change == 'incident': (fixture.state/'ESCALATE-1726').write_text('new incident')
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    elif change == 'handled':
                        data = fixture.bridge.load(); data['questions'][r['id']]['handled'] += '-changed'
                        fixture.bridge.save(data)
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = self._test_api.json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        else: row['stopped'] = True
                        path.write_text(self._test_api.json.dumps(row))
                    fixture.generation.return_value = 'b'*64
                    deadline = fixture.stored_question(r)['release_retry_after']
                    with self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=deadline), \
                            self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release: fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(r)
                    self.assertEqual((q['application'], q['release_attempts']),
                                     ('release-unrelated' if change in ('incident', 'epoch', 'stop') else 'failed', 3))
                    self.assertTrue((fixture.state/'ESCALATE-1726').is_file())
                    if change == 'incident':
                        self.assertEqual((fixture.state/'ESCALATE-1726').read_text(), 'new incident')
                        self.assertNotIn('تعذّر', self._test_api.tg.result_message(q))
                finally: fixture.doCleanups()

    def test_exhausted_release_sends_exact_command_diagnostic_once_and_keeps_incident(self):
        import subprocess
        r = self.defer_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        incident = (self.state/'ESCALATE-1726').read_bytes()
        stderr = 'sync exact snapshot refused: expected_revision='+('a'*64)+'; received_revision='+('b'*64)+'\n'
        run = subprocess.run
        def command(args, **kwargs):
            if args[:2] == ['bash', str(self._test_api.SUP/'unhold.sh')]:
                return subprocess.CompletedProcess(args, 3, '', stderr)
            return run(args, **kwargs)
        with self._test_api.patch.object(self._test_api.tg.subprocess, 'run', side_effect=command):
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertFalse(q['completion_pending'])
        self.assertIn('exit_code=3', q['application_message'])
        self.assertIn(stderr, q['application_message'])
        self.assertFalse(q['result_notification_pending'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == self._test_api.tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        rows = [self._test_api.json.loads(line) for line in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        results = [row for row in rows if row['event'] == 'unhold-result']
        self.assertEqual(len(results), 2)
        self.assertTrue(all(row['exit_code'] == 3 and row['stderr'] == stderr for row in results))
        self.assertEqual((self.state/'ESCALATE-1726').read_bytes(), incident)
        self.assertFalse(list(self.state.glob('ESCALATE-1726.handled-telegram-*')))
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_exhausted_backfill_reports_once_without_callback_message(self):
        r = self.defer_continue(); data = self.bridge.load()
        q = data['questions'].pop(r['id']); q.pop('message_id')
        data['continue_backfills'] = {q['receipt']['reference']: q}
        self.bridge.save(data)
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=self._test_api.tg.ReleaseDeferred('exact sync mismatch')):
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        q = self.bridge.load()['continue_backfills'][q['receipt']['reference']]
        self.assertEqual(q['release_attempts'], 3)
        self.assertFalse(q['result_notification_pending'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == self._test_api.tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        self.assertIn('exact sync mismatch', q['release_error'])
        self.assertIn('ثلاث محاولات', terminal[0]['text'])
        self.assertNotIn('exact sync mismatch', terminal[0]['text'])
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_legacy_exhausted_release_recovers_own_audit_reason_without_fourth_attempt(self):
        r = self.defer_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        q.update(release_attempts=3, completion_pending=False, notification_pending=False,
                 result_notification_pending=False, application_message='old generic exhausted message')
        q.pop('release_error'); self.bridge.save(data)
        reason = 'sync exact snapshot refused: expected_revision='+('a'*64)+'; received_revision='+('b'*64)
        self.bridge.audit('release-deferred', line=q['receipt']['line'], update_id=q['pending']['update_id'], reason=reason)
        # A newer diagnostic for another decision must not be attributed here.
        self.bridge.audit('release-deferred', line=q['receipt']['line']+1, update_id=q['pending']['update_id'], reason='wrong decision')
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=AssertionError('no fourth attempt')):
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertEqual(q['release_attempts'], 3)
        self.assertTrue(q['release_exhausted_notice'])
        self.assertEqual(q['release_error'], reason)
        self.assertIn(reason, q['application_message'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == self._test_api.tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())

    def test_exhausted_notice_delivery_retries_after_restart_without_releasing_again(self):
        r = self.defer_continue()
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=self._test_api.tg.ReleaseDeferred('exact sync mismatch')) as release:
            self.bridge.poll_once()
            original = self.transport.__call__
            failed = []
            def notify_failure(method, payload):
                if method == 'sendMessage' and not failed:
                    failed.append(True)
                    self.transport.calls.append((method, self._test_api.copy.deepcopy(payload)))
                    raise self._test_api.tg.HTTPFailure(400)
                return original(method, payload)
            self.bridge.injected_transport = notify_failure
            self.bridge.poll_once()
        self.assertEqual(release.call_count, 2)
        q = self.stored_question(r); text = self._test_api.tg.result_message(q)
        self.assertTrue(q['result_notification_pending'])
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=AssertionError('no fourth attempt')):
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        q = self.stored_question(r)
        self.assertFalse(q['result_notification_pending'])
        self.assertFalse(q['notification_pending'])
        attempts = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == text]
        self.assertEqual(len(attempts), 2)  # one refused send, one successful send
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
