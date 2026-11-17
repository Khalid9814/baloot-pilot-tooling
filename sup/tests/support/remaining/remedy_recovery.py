"""RemedyTests: remedy recovery methods; dependencies resolve through the public entry."""


class RemedyRecoveryMethods:
    def test_current_owner_decision_and_unchanged_escalation_are_never_retried(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        signature = self._test_api.R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        for status in ('owner-decision', 'escalated'):
            with self.subTest(status=status):
                self.previous(status, signature)
                self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
                self.assertIn('SKIP unchanged agreement '+status, self.logs())

    def test_changed_signature_can_retry_escalation_or_old_owner_decision(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('escalated', 'old')
        self.assertEqual(self.run_tick(), 0)
        command = self.child.call_args.args[0]
        self.assertEqual(command[:5], [self._test_api.sys.executable, str(self.a.root/'sup/agreement-producer.py'), '--slice-id', 'X1', '--retry'])
        self.assertIn('--evidence-dir', command); self.assertIn('--base', command)
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()

    def test_old_owner_decision_with_changed_inputs_can_start_fresh_round(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('owner-decision', 'old')
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertIn('--retry', self.child.call_args.args[0])

    def test_admitted_later_slice_still_remedies_first_earlier_request(self):
        self.request('DRY_RUN')
        self.report.update(result='ADMIT', slice=dict(slice_id='X2'))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[4], 'X1')

    def test_deferred_heavy_slice_does_not_starve_later_dry_run(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        self.load.side_effect = lambda state, remedy, sid: remedy == 'DRY_RUN'
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[4], 'X2')
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())
        self.assertIn('X1: SKIP governor', self.logs())

    def test_yellow_starvation_guard_runs_one_heavy_action_under_lock(self):
        self.request('AGREEMENT'); self.evidence()
        self.request('REWRITE', 2)
        self.load.side_effect = self._test_api.ORIGINAL_LOAD_ALLOWED
        with self._test_api.patch.object(self._test_api.governor_snapshot, 'decision', return_value=dict(level='yellow')):
            with self._test_api.patch.object(self._test_api.R.time, 'time', return_value=100):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_not_called()
            def execute(*args, **kwargs):
                with self._test_api.R.reservation(self.a.state, 'other') as fd:
                    self.assertIsNone(fd)
                return 0
            self.child.side_effect = execute
            with self._test_api.patch.object(self._test_api.R.time, 'time', return_value=100+self._test_api.R.STARVATION_SECONDS):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_called_once()
            deferred = self._test_api.json.loads((self.a.state/'plan-remedy-deferred.json').read_text())
            self.assertNotIn('X1:AGREEMENT', deferred)
            self.assertIn('X2:REWRITE', deferred)

    def test_tooling_changes_retry_failed_agreement_once_per_digest(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('failed', 'old')
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)
        for n, name in enumerate(self._test_api.R.AGREEMENT_TOOLING, 2):
            with self.subTest(tool=name):
                path = self.a.root/'sup'/name
                path.write_text(path.read_text()+'# tooling repaired\n')
                self.assertEqual(self.run_tick(), 1)
                self.assertEqual(self.run_tick(), 0)
                self.assertEqual(self.child.call_count, n)

    def test_tooling_change_cannot_retry_unknown_or_successful_agreement_outcome(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('failed', 'old')
        self.assertEqual(self.run_tick(), 0)
        receipts = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
        for status in ('running', 'succeeded'):
            with self.subTest(status=status):
                for receipt in receipts:
                    record = self._test_api.json.loads(receipt.read_text()); record['status'] = status
                    receipt.write_text(self._test_api.json.dumps(record))
                path = self.a.root/'sup/isolate.py'
                path.write_text(path.read_text()+'# changed\n')
                self.assertEqual(self.run_tick(), 0)
                self.child.assert_called_once()

    def test_legacy_failed_receipt_gets_one_tooling_bound_retry(self):
        packet = self.request('AGREEMENT'); evidence = self.evidence()
        signature = self._test_api.R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('failed', signature)
        identity = dict(slice=self.slices[0], request='AGREEMENT',
                        packet=self._test_api.R.hashlib.sha256(packet.read_bytes()).hexdigest(),
                        scope=self.scope, base=self.base, evidence=evidence,
                        ledger=self._test_api.R.hashlib.sha256(self.a.ledger.read_bytes()).hexdigest(),
                        chain=self._test_api.R.hashlib.sha256(self.a.chain.read_bytes()).hexdigest())
        attempts = self.a.state/'plan-remedy-attempts'; attempts.mkdir()
        legacy = attempts/(self._test_api.R.digest(identity)+'.json')
        legacy.write_text(self._test_api.json.dumps(dict(status='failed', rc=1)))
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self._test_api.json.loads(legacy.read_text()), dict(status='failed', rc=1))
        record = next(self._test_api.json.loads(p.read_text()) for p in attempts.glob('*.json') if p != legacy)
        self.assertEqual(record['tooling'], self._test_api.R.agreement_tooling(self.a.root))
        self.assertRegex(record['agreement_signature'], r'^[0-9a-f]{64}$')

    def test_tooling_change_retries_preinput_error_escalation_but_holds_disagreement(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        signature = self._test_api.R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('escalated', signature)
        last = self.a.agreements/'.rounds'/'X1'/'last.json'
        previous = self._test_api.json.loads(last.read_text())
        previous.update(rounds=[dict(status='failed', files={})], reason='invalid evidence extract')
        last.write_text(self._test_api.json.dumps(previous))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        previous['rounds'][0]['files']['inputs.md'] = 'fixed inputs'
        previous['reason'] = 'Codex did not explicitly assent to the final bytes'
        last.write_text(self._test_api.json.dumps(previous))
        (self.a.root/'sup/isolate.py').write_text('# repaired again\n')
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.previous('owner-decision', signature)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()

    def test_verified_answer_refreshes_existing_inputs_and_unfences_owner_ask(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        question, answer = 'X1: Which source?', 'Use the measured trace, including العربية.'
        evidence['open_questions'] = [question]
        path = self.a.evidence_dir/'X1.json'; path.write_text(self._test_api.json.dumps(evidence))
        self.owner.blocks.return_value = []
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/owner-ask.sh'))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        block = ('- 2026-11-12T01:02:03Z OWNER chat '+self._test_api.agreement_inputs.question_key('X1', question)+
                 ' Question: «'+question+'» Answer verbatim: «'+answer+'»')
        self.owner.blocks.return_value = [('10-10', block)]
        self.owner.block.return_value = block
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        refreshed = self._test_api.json.loads(path.read_text())
        self.assertEqual(refreshed['open_questions'], [])
        self.assertIn(dict(source='ledger:2026-11-12T01:02:03Z#L10', verbatim=block), refreshed['owner_instructions'])
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)

    def test_no_work_when_busy_hot_or_other_host(self):
        self.request('DRY_RUN')
        with self._test_api.patch.object(self._test_api.R, 'load_allowed', return_value=False):
            self.run_tick()
        with self._test_api.patch.dict(self._test_api.os.environ, {'BALOOT_HOST': 'sknana'}):
            self.run_tick()
        with (self.a.state/'.claimlock.mutex').open('a') as lock:
            self._test_api.fcntl.flock(lock, self._test_api.fcntl.LOCK_EX | self._test_api.fcntl.LOCK_NB)
            self.run_tick()
        self.child.assert_not_called()
        self.assertIn('SKIP governor', self.logs()); self.assertIn('lock busy', self.logs())

    def test_symlink_or_different_request_packet_refused(self):
        packet = self.request('DRY_RUN')
        packet.unlink(); packet.symlink_to(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'non-symlink'):
            self.run_tick()
        packet.unlink(); packet.write_text('valid')
        self.report['packet_requests'][0]['packet'] = str(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_tick()
        self.child.assert_not_called()
