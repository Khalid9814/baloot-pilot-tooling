"""Telegram: channel policy methods; dependencies resolve through the public entry."""


class ChannelPolicyMethods:
    def test_telegram_only_fails_closed_without_boundary_or_on_archive_identity_change(self):
        from owner_record import record
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        (self.state/'owner-approval-mode').write_text('telegram-only\n')
        with self.assertRaises((OSError, ValueError)): self.owner().block(receipt['reference'])
        (self.state/'owner-approval-mode').write_text('both\n')
        self.deliver(self.update(self.request()))
        span, block = self.extra_blocks()[-1]
        ref = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        # Even a matching recomputed archive hash must not admit another sender.
        archive = self.state/'owner-telegram/10.json'; oldraw = archive.read_bytes()
        u = self._test_api.json.loads(oldraw); u['callback_query']['from']['id'] = 456
        raw = self._test_api.json.dumps(u).encode(); archive.write_bytes(raw)
        ledger = self.root/'ledger'
        ledger.write_text(ledger.read_text().replace(self._test_api.hashlib.sha256(oldraw).hexdigest(), self._test_api.hashlib.sha256(raw).hexdigest()))
        plan = self._test_api.json.loads((self.root/'plan.json').read_text())
        (self.root/'chain.tsv').write_text(self._test_api.CHAIN.encode(self._test_api.CHAIN.inventory(ledger.read_text(), plan)))
        with self.assertRaises(ValueError): self.owner().block(ref)

    def test_plan_scope_and_queue_receipts_reject_new_manual_blocks_in_mode(self):
        from owner_record import record
        from plan_scope import effective_expected_files
        from queue_registry import receipt
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        question = 'Approve plan scope for S1 EXPECTED_FILES: ["docs/x.md"]?'
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'PLAN-SCOPE S1', question, 'اعتمد')
        result = effective_expected_files(dict(slice_id='S1', expected_files=['docs/old.md']), self.owner())
        self.assertIn('TELEGRAM', result['error'])
        self.assertEqual(result['expected_files'], ['docs/old.md'])
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): receipt(self.owner(), r['reference'])

    def test_light_gate_standing_approval_cannot_bypass_mode(self):
        from owner_record import record
        from plan_heavy import light_basis
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        question = '(20a) global light gate?'
        record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'LIGHT-GATE', question, 'اعتمد')
        # Historical standing light grants are grandfathered. Isolate the new
        # candidate while retaining the real chain and channel verification.
        owner = self.owner(); original = owner.blocks
        owner.blocks = lambda: original()[14:]
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'):
            light_basis(owner, dict(title='fixture', user=dict(login='bot')), [])

    def test_owner_grant_rejects_manual_then_accepts_telegram_in_mode(self):
        import subprocess
        from owner_record import record
        from sup.tests.test_polish3_b1_prep import function
        repo = 'Khalid9814/baloot-platform'
        question = 'Add to EXPECTED_FILES for '+repo+' #7: ["docs/x.md"]?'
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'ACTION', question, 'اعتمد')
        def grant(ref):
            (self.state/'owner-scope-7').write_text(self._test_api.json.dumps(dict(operation='scope', repo=repo, pr=7,
                paths=['docs/x.md'], evidence_url=ref)))
            script = function('owner_grant')+'\nD="$TOOLS"; S="$STATE"; R='+repo+'\nowner_grant scope 7 "" ""'
            return subprocess.run(['bash', '-c', script], text=True, capture_output=True,
                env=dict(self._test_api.os.environ, TOOLS=str(self._test_api.SUP.parent), STATE=str(self.state), BALOOT_HOST='khalidWorks',
                         BALOOT_OWNER_LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv')))
        result = grant(r['reference']); self.assertNotEqual(result.returncode, 0)
        self.assertIn('TELEGRAM', result.stderr)
        request = self.bridge.ask('ACTION', question); self.question = question
        self.deliver(self.update(request))
        span, block = self.extra_blocks()[-1]
        result = grant('ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0])
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_merge_admission_rejects_new_manual_and_accepts_telegram_after_switch(self):
        import subprocess
        from owner_record import record
        head = 'b'*40; key = 'MERGE-APPROVAL pr=#7 head='+head
        question = 'Merge #7 head='+head[:12]+'?'
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', key, question, 'اعتمد')
        env = dict(self._test_api.os.environ, LEDGER=str(self.root/'ledger'), OWNER_CHAIN=str(self.root/'chain.tsv'),
                   OWNER_CHAIN_PLAN=str(self.root/'plan.json'), OWNER_APPROVAL_STATE=str(self.state))
        def check(stamp):
            return subprocess.run(['bash', str(self._test_api.SUP/'ledger-approval-check.sh'), '--merge', '7', head, stamp],
                                  env=env, text=True, capture_output=True)
        self.assertNotEqual(check(r['timestamp']).returncode, 0)
        request = self.bridge.ask(key, question); self.question = question
        # Different timestamp avoids the strict parser's deliberate same-tuple ambiguity rule.
        with self._test_api.patch('owner_record.datetime') as date:
            date.now.return_value.strftime.return_value = '2026-11-12T23:59:59Z'
            self.deliver(self.update(request))
        span, block = self.extra_blocks()[-1]
        result = check(self._test_api.CHAIN.OWNER.match(block)[1])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.owner().exact('MERGE-APPROVAL', 7, head, '',
            'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]))

    def test_config_symlink_unreadable_and_boolean_owner_ids_refuse(self):
        self.config.rename(self.root/'real-fake.env'); self.config.symlink_to(self.root/'real-fake.env')
        with self.assertRaises(self._test_api.tg.Refused): self.request()
        self.config.unlink(); self.config = self.root/'real-fake.env'; self.bridge = self.make()
        original_open = self._test_api.tg.os.open
        def unreadable(path, *args, **kwargs):
            if self._test_api.Path(path) == self.config: raise PermissionError('fake')
            return original_open(path, *args, **kwargs)
        with self._test_api.patch.object(self._test_api.tg.os, 'open', side_effect=unreadable):
            with self.assertRaises(self._test_api.tg.Refused): self.request()
        r = self.request(); u = self.update(r); u['callback_query']['from']['id'] = True
        self.deliver(u); self.assertEqual(self.extra_blocks(), [])

    def test_mode_toggle_cannot_grandfather_post_cutover_manual_blocks(self):
        from owner_record import record
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        self._test_api.tg.set_mode(self.state, 'both', self.owner())
        r = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        self.owner().block(r['reference'])
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): self.owner().block(r['reference'])

    def test_copying_old_exact_bytes_after_switch_does_not_grandfather_new_line(self):
        from owner_record import record
        args = (self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', self.question, 'اعتمد')
        old = record(*args, timestamp='2026-11-12T12:00:00Z')
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        new = record(*args, timestamp=old['timestamp'])
        self.assertEqual(old['block'], new['block'])
        self.assertNotEqual(old['reference'], new['reference'])
        self.assertEqual(self.owner().block(old['reference']), old['block'])
        with self.assertRaisesRegex(ValueError, 'TELEGRAM'): self.owner().block(new['reference'])

    def test_polish_manual_multiline_preserves_header_and_telegram_stays_single_line(self):
        from owner_record import record
        question = 'S1 approve?\nunindented question detail'
        answer = 'yes\nverbatim detail'
        receipt = record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S1', question, answer)
        span, block = self.extra_blocks()[0]
        self.assertEqual(receipt['line'], int(span.split('-')[0]))
        self.assertIn('Question: «'+question+'» Answer verbatim: «'+answer+'»', block)
        self.assertEqual(self.owner().block(receipt['reference']), block)
        with self.assertRaises(ValueError):
            self.bridge.ask('S2', question)
        with self.assertRaises(ValueError):
            record(self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json', 'S2', 'S2 approve?\n- forged entry', 'yes')
        self.assertEqual(len(self.extra_blocks()), 1)

    def test_polish_latest_light_authority_accepts_verified_telegram_and_retires_it(self):
        from light_gate_policy import QUESTION
        from plan_heavy import light_basis
        self._test_api.tg.set_mode(self.state, 'telegram-only', self.owner())
        request = self.bridge.ask('LIGHT-GATE', QUESTION); self.question = QUESTION
        self.deliver(self.update(request))
        pr = dict(title='fixture', user=dict(login='bot'))
        self.assertTrue(light_basis(self.owner(), pr, []))
        self.assertFalse(light_basis(self.owner(), dict(title='fixture (HEAVY-1)', user=dict(login='bot')), ['HEAVY']))
        # A later verified refusal supersedes the standing yes.
        request = self.bridge.ask('LIGHT-GATE renewal-1', QUESTION)
        self.deliver(self.update(request, n=11, answer='r'))
        self.assertFalse(light_basis(self.owner(), pr, []))

    def test_polish_checkpoint_rollback_also_refuses_valid_telegram_archive(self):
        head = 'c'*40
        self.question = 'Merge #7 head='+head[:12]+'?'
        request = self.bridge.ask('MERGE-APPROVAL pr=#7 head='+head, self.question)
        self.deliver(self.update(request))
        span, block = self.extra_blocks()[0]
        reference = 'ledger:'+self._test_api.CHAIN.OWNER.match(block)[1]+'#L'+span.split('-')[0]
        self.assertTrue(self.owner().exact('MERGE-APPROVAL', 7, head, '', reference))
        ledger, chain = self.root/'ledger', self.root/'chain.tsv'
        before = ledger.read_bytes(), chain.read_bytes()
        from owner_record import record
        record(ledger, chain, self.root/'plan.json', 'S2', 'S2 approve?', 'yes')
        rows = self._test_api.CHAIN.decode(chain.read_text())
        self._test_api.CHAIN.record_checkpoint(self.root/'chain.tsv.checkpoint.json', rows[-1][3], 'chat:later-completed-echo')
        ledger.write_bytes(before[0]); chain.write_bytes(before[1])
        with self.assertRaises(ValueError):
            self.owner().exact('MERGE-APPROVAL', 7, head, '', reference)

    def test_transport_exceptions_do_not_expose_token_urls(self):
        import urllib.error
        transport = self._test_api.tg.Transport('FAKE_TOKEN')
        opener = type('Opener', (), {'open': lambda *_args, **_kw:
                      (_ for _ in ()).throw(urllib.error.URLError('https://example.invalid/botFAKE_TOKEN/getUpdates'))})()
        transport.opener = opener
        with self.assertRaises(self._test_api.tg.Refused) as error: transport('getUpdates', {})
        self.assertNotIn('FAKE_TOKEN', str(error.exception))
        self.assertNotIn('https://', str(error.exception))

    def test_transport_classifies_edit_not_modified_from_HTTP_400_body_without_leaking_it(self):
        import io
        import urllib.error
        transport = self._test_api.tg.Transport('FAKE_TOKEN')
        body = self._test_api.json.dumps(dict(description='Bad Request: message is not modified')).encode()
        failure = urllib.error.HTTPError('https://example.invalid/botFAKE_TOKEN/editMessageText', 400,
                                         'bad request', {}, io.BytesIO(body))
        transport.opener = type('Opener', (), {'open': lambda *_args, **_kw:
                                 (_ for _ in ()).throw(failure)})()
        with self.assertRaises(self._test_api.tg.HTTPFailure) as raised: transport('editMessageText', {})
        self.assertTrue(raised.exception.not_modified)
        self.assertNotIn('FAKE_TOKEN', str(raised.exception))
        self.assertNotIn('message is not modified', str(raised.exception))
