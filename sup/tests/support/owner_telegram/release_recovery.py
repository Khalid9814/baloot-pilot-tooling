"""Telegram: release recovery methods; dependencies resolve through the public entry."""


class ReleaseRecoveryMethods:
    def test_continue_canonical_accept_uses_real_verifier_and_central_lifecycle(self):
        request = self.continuation_request()
        with self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        self.assert_continue_release(release)
        grant = self._test_api.json.loads((self.state/'owner-continue-1726').read_text())
        self.assertEqual(grant, dict(operation='continue', repo=self._test_api.tg.REPO, pr=1726, checkpoint=10,
            allowance=3, incident_sha256=self._test_api.tg.continue_grant(self.question)['incident_sha256'],
            evidence_url=self.stored_question(request)['receipt']['reference']))
        row = self._test_api.json.loads((self.state/'pr-lifecycle-1726.json').read_text())
        self.assertEqual((row['stopped'], row['epoch'], row['count']), (False, 1, 0))
        self.assertEqual((self.state/'nochange-count-1726').read_text(), '0\n')
        self.assertTrue(list((self.state/'owner-grants').glob('continue-1726-*.json')))
        self.assertIn('continue-applied', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_continue_noncanonical_incident_missing_refuses_L2999_form(self):
        request = self.continuation_request(incident=False)
        with self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        self.assertFalse((self.state/'owner-continue-1726').exists())
        self.assertTrue(self._test_api.json.loads((self.state/'pr-lifecycle-1726.json').read_text())['stopped'])
        self.assertIn('required incident hash missing', (self.root/'baloot-log.txt').read_text())
        for text in [self.question.replace('#1726', '#01726'), self.question.replace('checkpoint=10', 'checkpoint=010'),
                     self.question.replace('for 3', 'for 03'), self.question.replace('repairs for', 'repairs  for'),
                     self.question.replace(self._test_api.tg.REPO, 'other/repo')]:
            self.assertIsNone(self._test_api.tg.continue_grant(text))

    def test_continue_deferred_release_retries_on_poll_without_replaying_grant(self):
        r = self.defer_continue()
        before = (self.state/'pr-lifecycle-1726.json').read_bytes()
        receipt = next((self.state/'owner-grants').iterdir()).read_bytes()
        self.bridge = self.make()
        with self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['application'], 'applied')
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)
        self.assertEqual(next((self.state/'owner-grants').iterdir()).read_bytes(), receipt)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_already_released_grant_reconciles_before_any_attempt_and_notifies_once(self):
        request = self.externally_released_continue()
        # Later repair work must not force replay of the consumed continuation.
        (self.state/'fixcount-1726').write_text('11')
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'command', return_value=self._test_api.json.dumps(dict(state='OPEN', labels=[dict(name='autopilot:needs-fix')]))) as view, \
                self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release, \
                self._test_api.patch.object(self._test_api.tg.Bridge, 'apply_continue') as apply:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called(); apply.assert_not_called()
        view.assert_called_once_with(['gh', 'pr', 'view', '1726', '-R', self._test_api.tg.REPO, '--json', 'state,labels'], timeout=30)
        q = self.stored_question(request)
        self.assertEqual((q['application'], q['release_attempts'], q['completion_pending']), ('applied', 3, False))
        self.assertEqual([p['text'] for m, p in self.transport.calls if m == 'sendMessage'], [self._test_api.tg.result_message(q)])
        rows = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(sum(r['event'] == 'continue-applied' for r in rows), 1)
        self.assertEqual(sum(r['event'] == 'release-attempt' for r in rows), 3)

    def test_new_unrelated_escalation_is_preserved_and_never_fails_the_prior_approval(self):
        for held in (False, True):
            with self.subTest(held=held):
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    request = fixture.externally_released_continue()
                    escalation = fixture.state/'ESCALATE-1726'
                    escalation.write_text('primary-evidence-collection new incident\n')
                    labels = [dict(name='autopilot:hold')] if held else []
                    with self._test_api.patch.object(fixture.bridge, 'command', return_value=self._test_api.json.dumps(dict(labels=labels))), \
                            self._test_api.patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once(); fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(request)
                    self.assertEqual(q['application'], 'release-unrelated')
                    self.assertEqual(escalation.read_text(), 'primary-evidence-collection new incident\n')
                    self.assertTrue(self._test_api.Path(q['handled']).is_file())
                    notices = [p['text'] for m, p in fixture.transport.calls if m == 'sendMessage']
                    self.assertEqual(notices, [self._test_api.tg.result_message(q)])
                    self.assertNotIn('تعذّر', notices[0])
                finally: fixture.doCleanups()

    def test_new_incident_between_grant_and_first_release_cannot_be_renamed(self):
        request = self.continuation_request(); original_release = self.bridge.release
        def new_incident(data, q, pr, operation):
            self.assertIn('release_binding', q)
            (self.state/'ESCALATE-1726').write_text('primary-evidence-collection')
            return original_release(data, q, pr, operation)
        with self._test_api.patch.object(self.bridge, 'release', side_effect=new_incident), self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.deliver(self.update(request))
        release.assert_not_called()
        q = self.stored_question(request)
        self.assertEqual(q['application'], 'release-unrelated')
        self.assertEqual((self.state/'ESCALATE-1726').read_text(), 'primary-evidence-collection')
        self.assertFalse(self._test_api.Path(q['handled']).exists())

    def test_reconciliation_waits_for_authoritative_labels_without_releasing_again(self):
        request = self.externally_released_continue()
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'command', side_effect=self._test_api.tg.Refused('GitHub unavailable')), \
                self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            for _ in range(3): self.bridge = self.make(); self.bridge.poll_once()
        release.assert_not_called()
        q = self.stored_question(request)
        self.assertEqual(q['application'], 'release-unconfirmed')
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'sendMessage']), 1)
        with self._test_api.patch.object(self.bridge, 'command', return_value=self._test_api.json.dumps(dict(state='OPEN', labels=[dict(name='autopilot:needs-fix')]))), \
                self._test_api.patch.object(self._test_api.tg.time, 'time', return_value=self.stored_question(request)['release_reconcile_after']), \
                self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        release.assert_not_called()
        self.assertEqual(self.stored_question(request)['application'], 'applied')
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'sendMessage']), 2)

    def test_reconciliation_requires_open_schedulable_pr_and_unchanged_generation(self):
        for state, generation in (('CLOSED', 'a'*64), ('OPEN', 'b'*64)):
            with self.subTest(state=state, generation=generation):
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    request = fixture.externally_released_continue()
                    fixture.bridge.release_generation = lambda: generation
                    snapshot = self._test_api.json.dumps(dict(state=state, labels=[dict(name='autopilot:needs-fix')]))
                    with self._test_api.patch.object(fixture.bridge, 'command', return_value=snapshot), \
                            self._test_api.patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once()
                    release.assert_not_called()
                    self.assertEqual(fixture.stored_question(request)['application'], 'release-unconfirmed')
                finally: fixture.doCleanups()

    def test_reconciliation_requires_exact_handled_binding_and_resumed_epoch(self):
        for change in ('hash', 'grant', 'epoch', 'stopped', 'receipt', 'original-open'):
            with self.subTest(change=change):
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    request = fixture.externally_released_continue()
                    q = fixture.stored_question(request)
                    if change == 'hash': self._test_api.Path(q['handled']).write_text('different incident')
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    elif change == 'original-open': (fixture.state/'ESCALATE-1726').write_bytes(self._test_api.Path(q['handled']).read_bytes())
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = self._test_api.json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        elif change == 'grant': row['grant'] = 'f'*64
                        else: row['stopped'] = True
                        path.write_text(self._test_api.json.dumps(row))
                    with self._test_api.patch.object(fixture.bridge, 'command') as view, self._test_api.patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once()
                    view.assert_not_called(); release.assert_not_called()
                    self.assertEqual(fixture.stored_question(request)['application'], 'failed')
                    self.assertFalse(any(m == 'sendMessage' for m, _ in fixture.transport.calls))
                finally: fixture.doCleanups()

    def test_continue_legacy_L3000_failed_deferral_is_recovered_by_next_poll(self):
        r = self.defer_continue(); data = self.bridge.load(); q = data['questions'][r['id']]
        q.update(application='failed', completion_pending=False,
                 application_message='تم استلام الاعتماد لكن تعذّر تطبيقه: PR state changed during sync; release deferred')
        for key in ('release_binding', 'release_attempts'): q.pop(key)
        self.bridge.save(data); self.bridge = self.make()
        with self._test_api.patch.object(self.bridge, 'apply_continue', side_effect=AssertionError('must not replay')), \
             self._test_api.patch.object(self.bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(r)['application'], 'applied')
        self.assertEqual(self._test_api.json.loads((self.state/'pr-lifecycle-1726.json').read_text())['epoch'], 1)

    def test_continue_release_retries_are_bounded_across_restarts(self):
        r = self.defer_continue()
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold', side_effect=self._test_api.tg.ReleaseDeferred('sync unavailable')) as release:
            for _ in range(5): self.bridge = self.make(); self.bridge.poll_once()
        self.assertEqual(release.call_count, 2)
        q = self.stored_question(r)
        self.assertEqual((q['application'], q['release_attempts'], q['completion_pending']), ('release-deferred', 3, False))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertTrue((self.state/'ESCALATE-1726').is_file())
        self.assertIn('sync unavailable', q['application_message'])
        self.assertIn('PR #1726', q['application_message'])
        terminal = [p for m,p in self.transport.calls if m == 'sendMessage' and p['text'] == self._test_api.tg.result_message(q)]
        self.assertEqual(len(terminal), 1)
