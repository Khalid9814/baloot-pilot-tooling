"""Telegram: receipts methods; dependencies resolve through the public entry."""


class ReceiptsMethods:
    def test_happy_path_one_block_archive_offset_and_receipt(self):
        request = self.request()
        self.assertEqual(request['question_sha256'], self._test_api.hashlib.sha256(self.question.encode()).hexdigest())
        keyboard = self.transport.calls[1][1]['reply_markup']['inline_keyboard'][0]
        self.assertEqual([b['text'] for b in keyboard], ['اعتمد', 'لا'])
        self.assertTrue(all(len(b['callback_data'].encode()) <= 64 and self.question not in b['callback_data'] for b in keyboard))
        update = self.update(request)
        self.deliver(update)
        blocks = self.extra_blocks()
        self.assertEqual(len(blocks), 1)
        span, block = blocks[0]
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertEqual(self.owner().approved('S1', {'evidence_url': ref})['answer'], 'اعتمد')
        raw = (self.state/'owner-telegram/10.json').read_bytes()
        self.assertEqual(self._test_api.json.loads(raw), update)
        self.assertIn('raw_sha256='+self._test_api.hashlib.sha256(raw).hexdigest(), block)
        self.assertIn('TELEGRAM update_id=10 message_id=71 from=123', block)
        self.assertEqual((self.state/'owner-telegram/10.json').stat().st_mode & 0o777, 0o600)
        self.assertEqual(self._test_api.json.loads((self.state/'owner-telegram-state.json').read_text())['offset'], 11)
        methods = [m for m, _ in self.transport.calls]
        self.assertEqual(methods.count('answerCallbackQuery'), 1)
        self.assertLess(methods.index('answerCallbackQuery'), methods.index('sendMessage', 3))
        self.assertEqual(methods[-1], 'editMessageText')
        self.assertIn('سُجّل: اعتمد', self.transport.calls[-1][1]['text'])
        self.assertIn(span.split('-')[0], self.transport.calls[-1][1]['text'])

    def test_refusal_is_verbatim_and_not_approval(self):
        request = self.request(); self.deliver(self.update(request, answer='r'))
        span, block = self.extra_blocks()[0]
        self.assertIn('Answer verbatim: «لا»', block)
        with self.assertRaises(ValueError):
            self.owner().approved('S1', {'evidence_url': 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]})

    def test_spoofs_wrong_chat_nonce_message_free_text_refused(self):
        request = self.request()
        updates = []
        for field, value in [('from', 999), ('chat', 999), ('message', 72), ('nonce', 'wrong')]:
            u = self.update(request, 20+len(updates)); c = u['callback_query']
            if field == 'from': c['from']['id'] = value
            elif field == 'chat': c['message']['chat']['id'] = value
            elif field == 'message': c['message']['message_id'] = value
            else: c['data'] = 'ot:'+value+':a'
            updates.append(u)
        updates.append({'update_id': 30, 'message': {'from': {'id': 123}, 'chat': {'id': 123}, 'text': 'اعتمد'}})
        for u in updates: self.deliver(u)
        self.assertEqual(self.extra_blocks(), [])
        audit = (self.state/'owner-telegram.audit.jsonl').read_text()
        self.assertEqual(audit.count('"event": "refused"'), 5)
        self.assertNotIn('FAKE_TOKEN', audit)

    def test_replay_and_double_answer_even_after_restart(self):
        r = self.request(); u = self.update(r); self.deliver(u)
        self.bridge = self.make()
        self.deliver(u); self.deliver(self.update(r, 11, 'r'))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertIn('refused', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_edited_question_bytes_and_callback_message_refused(self):
        r = self.request()
        u = self.update(r); u['callback_query']['message']['text'] += ' '
        self.deliver(u)
        statefile = self.state/'owner-telegram-state.json'
        data = self._test_api.json.loads(statefile.read_text())
        data['questions'][r['id']]['question'] += ' '
        statefile.write_text(self._test_api.json.dumps(data))
        self.deliver(self.update(r, 11))
        self.assertEqual(self.extra_blocks(), [])

    def test_missing_bad_permission_and_wrong_owner_config_fail_closed(self):
        self.config.unlink()
        with self.assertRaises(self._test_api.tg.Refused): self.request()
        self.assertEqual(self.transport.calls, [])
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        self.config.chmod(0o644)
        with self.assertRaises(self._test_api.tg.Refused): self.request()
        self.config.chmod(0o600)
        with self._test_api.patch.object(self._test_api.tg.os, 'getuid', return_value=self._test_api.os.getuid()+1):
            with self.assertRaises(self._test_api.tg.Refused): self.request()
        self.assertEqual(self.transport.calls, [])

    def test_delivery_idempotent_key_bytes_pinned_and_transient_only_retry(self):
        self.transport.failures = [self._test_api.tg.HTTPFailure(500), self._test_api.tg.HTTPFailure(429)]
        r = self.request()
        self.assertEqual(self.request(), r)
        self.bridge = self.make(); self.assertEqual(self.request(), r)
        self.assertEqual([m for m, _ in self.transport.calls].count('sendMessage'), 4)
        with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask('S1', self.question+' ')

    def test_retry_after_respected_and_transient_exhaustion_is_bounded(self):
        sleeps = []; self.bridge.sleep = sleeps.append
        self.transport.failures = [self._test_api.tg.HTTPFailure(429, 65)]
        self.request()
        self.assertEqual(sum(sleeps), 65)
        self.transport.failures = [self._test_api.tg.HTTPFailure(503)]*4
        before = len(self.transport.calls)
        with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask('S2', 'S2 approve?')
        self.assertEqual(len(self.transport.calls)-before, 4)
        with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask('S2', 'S2 approve?')
        self.assertEqual(len(self.transport.calls)-before, 4)

    def test_permanent_and_ambiguous_failure_never_automatically_resend(self):
        for failure in [self._test_api.tg.HTTPFailure(400), OSError('fake timeout URL with token FAKE_TOKEN')]:
            with self.subTest(failure=type(failure).__name__):
                self.transport.failures = [failure]
                with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(str(type(failure)), self.question)
                count = len(self.transport.calls)
                with self.assertRaises(self._test_api.tg.Refused): self.bridge.ask(str(type(failure)), self.question)
                self.assertEqual(len(self.transport.calls), count)
        self.assertNotIn('FAKE_TOKEN', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_mode_grandfathers_old_but_rejects_new_manual_block(self):
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        old = self.owner().blocks()[0]
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(old[1])[1]+'#L'+old[0].split('-')[0]
        self.assertEqual(self.owner().block(ref), old[1])
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'):
            self.owner().block(receipt['reference'])
        self.request(); self.deliver(self.update(self.request()))
        self.assertEqual(len(self.extra_blocks()), 2)
        span, block = self.extra_blocks()[-1]
        self.owner().block('ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])

    def test_archive_tamper_and_missing_refused_by_owner(self):
        self.deliver(self.update(self.request()))
        span, block = self.extra_blocks()[0]
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        archive = self.state/'owner-telegram/10.json'
        archive.write_text('{}')
        with self.assertRaises(ValueError): self.owner().block(ref)
        archive.unlink()
        with self.assertRaises((OSError, ValueError)): self.owner().block(ref)

    def test_archive_collision_never_overwritten(self):
        r = self.request()
        archive = self.state/'owner-telegram/10.json'; archive.parent.mkdir(exist_ok=True)
        archive.write_text('ORIGINAL'); archive.chmod(0o600)
        with self.assertRaises((ValueError, self._test_api.tg.Refused)): self.deliver(self.update(r))
        self.assertEqual(archive.read_text(), 'ORIGINAL')
        self.assertEqual(self.extra_blocks(), [])

    def test_merge_parser_accepts_channel_and_mode_enforces_it(self):
        import subprocess
        head = 'a'*40
        r = self.bridge.ask('MERGE-APPROVAL pr=#7 head='+head, 'Merge #7 head='+head[:12]+'?')
        self.question = r['question']; self.deliver(self.update(r))
        span, block = self.extra_blocks()[0]
        env = dict(self._test_api.os.environ, LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv'),
                   OWNER_CHAIN_PLAN=str(self.root/'plan.json'), OWNER_APPROVAL_STATE=str(self.state))
        result = subprocess.run(['bash', str(self._test_api.SUP/'ledger-approval-check.sh'), '--merge', '7', head,
                                 self._test_api.CHAIN.OWNER.match(block)[1]], env=env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_exact_wire_json_and_snapshot_reader_preserve_receipt(self):
        r = self.request(); u = self.update(r)
        raw = self._test_api.json.dumps(u, ensure_ascii=True, indent=2).encode()
        envelope = b'{"ok":true,"result":['+raw+b']}'
        updates = self._test_api.tg.raw_updates(envelope)
        self.assertEqual(updates[0].raw, raw)
        self.transport.updates = updates; self.bridge.poll_once()
        self.assertEqual((self.state/'owner-telegram/10.json').read_bytes(), raw)
        span, block = self.extra_blocks()[0]
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        inputs = {}
        def reader(path, missing=None):
            inputs[str(path)] = path.read_bytes() if path.exists() else missing
            return inputs[str(path)]
        owner = self.owner(); owner.read_file = reader
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertEqual(owner.block(ref), block)
        self.assertEqual(set(inputs), {str(self.state/n) for n in
            ('owner-approval-mode', 'owner-approval-cutover.json', 'owner-telegram/10.json')})
        owner.read_file = lambda path, missing=None: inputs[str(path)]
        (self.state/'owner-telegram/10.json').unlink()
        self.assertEqual(owner.block(ref), block)

    def test_journal_and_outbox_crash_recovery_append_only_once(self):
        import owner_record
        r = self.request(); u = self.update(r)
        original = owner_record.atomic
        def crash(path, raw):
            if self._test_api.Path(path) == self.root/'chain.tsv': raise OSError('simulated chain install failure')
            return original(path, raw)
        with self._test_api.patch.object(owner_record, 'atomic', side_effect=crash):
            with self.assertRaises(OSError): self.deliver(u)
        self.assertTrue((self.root/'ledger.owner-record.pending.json').exists())
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertFalse((self.root/'ledger.owner-record.pending.json').exists())
        data = self._test_api.json.loads(self.bridge.store.read_text())
        q = data['questions'][r['id']]
        q['status'] = 'recording'  # crash after record, before durable outbox receipt
        self.bridge.store.write_text(self._test_api.json.dumps(data))
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_manual_writer_retains_distinct_line_numbers_in_same_second(self):
        from owner_record import record
        receipts = [record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                           'S1', self.question, 'اعتمد', timestamp='2026-11-12T12:00:00Z') for _ in range(2)]
        self.assertEqual([r['line'] for r in receipts], [2313, 2314])
        self.assertEqual(len(self.extra_blocks()), 2)

    def test_failed_notification_never_rolls_back_or_duplicates_ledger(self):
        r = self.request()
        original = self.transport.__call__
        def transport(method, payload):
            if method == 'answerCallbackQuery': raise self._test_api.tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = transport
        self.deliver(self.update(r))
        self.bridge = self.make(); self.deliver(self.update(r))
        self.assertEqual(len(self.extra_blocks()), 1)
        self.assertIn('notification-failed', (self.state/'owner-telegram.audit.jsonl').read_text())

    def test_callback_ack_precedes_ledger_and_failed_old_ack_is_never_retried(self):
        r = self.request(); events = []
        original_record = self._test_api.tg.record; original_transport = self.transport.__call__
        def transport(method, payload):
            if method == 'answerCallbackQuery':
                events.append('ack')
                self.assertEqual(payload['text'], 'تم الاستلام، جارٍ التسجيل والتطبيق')
                raise self._test_api.tg.HTTPFailure(400, description='Bad Request: query is too old and response timeout expired')
            return original_transport(method, payload)
        def record(*args, **kwargs):
            events.append('ledger')
            self.assertEqual(events, ['ack', 'ledger'])
            return original_record(*args, **kwargs)
        self.bridge.injected_transport = transport
        with self._test_api.patch.object(self._test_api.tg, 'record', side_effect=record): self.deliver(self.update(r))
        self.bridge = self.make(); self.bridge.injected_transport = transport
        self.deliver(self.update(r)); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(events, ['ack', 'ledger'])
        self.assertFalse(self.stored_question(r)['notification_pending'])
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_rejected_callback_ack_is_neutral_and_never_records(self):
        r = self.request(); u = self.update(r); u['callback_query']['from']['id'] = 999
        self.deliver(u); self.deliver(u)
        acks = [p for m, p in self.transport.calls if m == 'answerCallbackQuery']
        self.assertEqual([p['text'] for p in acks], ['تعذّر قبول هذا الرد.'])
        self.assertEqual(self.extra_blocks(), [])

    def test_all_accepted_callbacks_in_batch_ack_before_first_ledger_write(self):
        r = self.request(); second = self.bridge.ask('S2', self.question)
        self.transport.updates = [self.update(r, 10), self.update(second, 11)]
        original_record = self._test_api.tg.record
        def record(*args, **kwargs):
            acks = [p['callback_query_id'] for m, p in self.transport.calls if m == 'answerCallbackQuery']
            self.assertEqual(acks, ['cb10', 'cb11'])
            return original_record(*args, **kwargs)
        with self._test_api.patch.object(self._test_api.tg, 'record', side_effect=record): self.bridge.poll_once()
        self.assertEqual(len(self.extra_blocks()), 2)

    def test_ack_is_not_repeated_after_crash_during_record(self):
        r = self.request(); u = self.update(r)
        with self._test_api.patch.object(self._test_api.tg, 'record', side_effect=OSError('fixture crash')):
            with self.assertRaises(OSError): self.deliver(u)
        self.bridge = self.make(); self.deliver(u)
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'answerCallbackQuery']), 1)
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_already_modified_edit_400_finishes_legacy_notification(self):
        r = self.request(); self.deliver(self.update(r))
        data = self.bridge.load(); q = data['questions'][r['id']]
        q.pop('notified_text_sha256'); q['notification_pending'] = True
        self.bridge.save(data); self.transport.updates = []
        original = self.transport.__call__; edits = []
        def transport(method, payload):
            if method == 'editMessageText':
                edits.append(payload)
                raise self._test_api.tg.HTTPFailure(400, description='Bad Request: message is not modified: specified new message content is exactly the same')
            return original(method, payload)
        self.bridge.injected_transport = transport
        self.bridge.poll_once(); self.bridge = self.make(); self.bridge.injected_transport = transport
        self.bridge.poll_once()
        self.assertEqual(len(edits), 1)
        self.assertFalse(self.stored_question(r)['notification_pending'])

    def test_successful_edit_not_retried_when_result_notification_retries(self):
        r = self.scope_request(); original = self.transport.__call__; sends = []
        def transport(method, payload):
            if method == 'sendMessage' and 'تم تطبيق' in payload['text']:
                sends.append(payload)
                if len(sends) == 1: raise self._test_api.tg.HTTPFailure(400)
            return original(method, payload)
        self.bridge.injected_transport = transport
        with self._test_api.patch.object(self.bridge, 'unhold'):
            self.deliver(self.update(r)); self.transport.updates = []; self.bridge.poll_once()
        self.assertEqual(len(sends), 2)
        self.assertEqual(len([1 for m, _ in self.transport.calls if m == 'editMessageText']), 1)
        self.assertFalse(self.stored_question(r)['notification_pending'])
