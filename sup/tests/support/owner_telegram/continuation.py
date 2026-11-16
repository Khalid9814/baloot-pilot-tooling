"""Telegram: continuation methods; dependencies resolve through the public entry."""


class ContinuationMethods:
    def test_continue_deferred_release_cannot_release_changed_incident_epoch_or_receipt(self):
        for change in ('incident', 'epoch', 'receipt', 'stop'):
            with self.subTest(change=change):
                # Isolate each authorization change with a fresh fixture.
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    r = fixture.defer_continue()
                    if change == 'incident':
                        path = fixture.state/'ESCALATE-1726'; path.write_text('new incident'); self._test_api.os.utime(path, (1, 1))
                    elif change == 'receipt': next((fixture.state/'owner-grants').iterdir()).unlink()
                    else:
                        path = fixture.state/'pr-lifecycle-1726.json'; row = self._test_api.json.loads(path.read_text())
                        if change == 'epoch': row['epoch'] += 1
                        else: row['stopped'] = True
                        path.write_text(self._test_api.json.dumps(row))
                    with self._test_api.patch.object(fixture.bridge, 'unhold') as release: fixture.bridge.poll_once()
                    release.assert_not_called()
                    q = fixture.stored_question(r)
                    self.assertEqual(q['application'], 'release-unrelated' if change in ('incident', 'epoch', 'stop') else 'failed')
                    self.assertTrue((fixture.state/'ESCALATE-1726').is_file())
                    if change == 'incident':
                        self.assertEqual((fixture.state/'ESCALATE-1726').read_text(), 'new incident')
                        self.assertNotIn('تعذّر', self._test_api.tg.result_message(q))
                finally: fixture.doCleanups()

    def test_continue_verify_failure_removes_new_grant(self):
        self.assert_continue_verification_rollback(None)

    def test_continue_verify_failure_restores_previous_grant(self):
        self.assert_continue_verification_rollback(b'{"old":"grant"}')

    def test_continue_replay_refuses_after_restart_and_new_stop(self):
        request = self.continuation_request(); update = self.update(request)
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.deliver(update)
            marker = (self.state/'owner-continue-1726').read_bytes()
            from pr_lifecycle import transact
            transact(self.state, 1726, 'stop')
            escalation = self.state/'ESCALATE-1726'
            escalation.write_text('1726 nochange-owner incident\n'); self._test_api.os.utime(escalation, (1, 1))
            before = (self.state/'pr-lifecycle-1726.json').read_bytes()
            self.bridge = self.make(); self.deliver(update)
            q = self.stored_question(request)
            q.pop('application')  # even a lost outbox application flag cannot reuse the receipt
            q['pending']['update_id'] = 'different-outbox-id'
            with self.assertRaisesRegex(ValueError, 'replay'):
                self.bridge.apply_continue(self.bridge.load(), q, self._test_api.tg.continue_grant(self.question))
        self.assert_continue_release(release)
        self.assertEqual((self.state/'owner-continue-1726').read_bytes(), marker)
        self.assertEqual((self.state/'pr-lifecycle-1726.json').read_bytes(), before)

    def test_continue_backfills_preupgrade_recorded_only_approval_next_cycle(self):
        request = self.continuation_request()
        with self._test_api.patch.object(self._test_api.tg, 'APPLIERS', ((self._test_api.tg.pr_scope, 'apply_scope'),)):
            self.deliver(self.update(request))
        self.assertEqual(self.stored_question(request)['application'], 'recorded-only')
        self.transport.updates = []
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.bridge = self.make(); self.bridge.poll_once(); self.bridge.poll_once()
        self.assert_continue_release(release)
        self.assertEqual(self.stored_question(request)['application'], 'applied')

    def test_continue_backfills_ledger_without_outbox_and_never_replays(self):
        self.continuation_request()
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         'CONTINUE-1726', self.question, 'اعتمد')
        self.transport.updates = []
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge = self.make(); self.bridge.poll_once()
        self.assert_continue_release(release, 'ledger-'+str(receipt['line']))
        self.assertEqual(self._test_api.json.loads((self.state/'owner-continue-1726').read_text())['evidence_url'], receipt['reference'])

    def test_continue_noncanonical_ledger_backfill_audits_once(self):
        self.continuation_request(incident=False)
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         'CONTINUE-1726-C10', self.question, 'اعتمد')
        self.transport.updates = []
        with self._test_api.patch.object(self._test_api.tg.Bridge, 'unhold') as release:
            self.bridge.poll_once(); self.bridge.poll_once()
        release.assert_not_called()
        self.assertFalse((self.state/'owner-continue-1726').exists())
        audits = [self._test_api.json.loads(s) for s in (self.state/'owner-telegram.audit.jsonl').read_text().splitlines()]
        self.assertEqual(len([a for a in audits if a['event']=='continue-refused' and a['line']==receipt['line']]), 1)

    def test_continue_backfill_requires_exact_affirmative_button_value(self):
        from owner_record import record
        for answer in ('نعم', 'موافق', 'yes', 'approved'):
            with self.subTest(answer=answer):
                fixture = self._test_api.Telegram(); fixture.setUp()
                try:
                    fixture.continuation_request(incident=False)
                    receipt = record(fixture.root/'ledger', fixture.root/'chain.tsv', fixture.root/'plan.json',
                                     'CONTINUE-SYNONYM-'+str(len(answer)), fixture.question, answer)
                    fixture.transport.updates = []
                    with self._test_api.patch.object(fixture.bridge, 'unhold') as release:
                        fixture.bridge.poll_once()
                    release.assert_not_called()
                    self.assertFalse((fixture.state/'owner-continue-1726').exists())
                    q = fixture.bridge.load()['continue_backfills'][receipt['reference']]
                    self.assertEqual(q['application'], 'refused')
                finally: fixture.doCleanups()
