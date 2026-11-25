"""End-to-end single-use correction for LR119-F0 owner questions."""
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from agreement_inputs import answered_inputs, question_key
from plan_owner import Owner
from sup.tests.owner_fixture import write
import owner_telegram as tg

class FakeTransport:
    def __init__(self):
        self.calls = []
        self.updates = []
        self.next_id = 70

    def __call__(self, method, payload):
        self.calls.append((method, copy.deepcopy(payload)))
        if method == 'getUpdates':
            return self.updates
        if method == 'sendMessage':
            self.next_id += 1
            return dict(message_id=self.next_id, chat={'id': 123}, text=payload['text'])
        if method == 'editMessageText':
            return dict(message_id=payload['message_id'], chat={'id': 123}, text=payload['text'])
        return True

class OwnerQuestionCorrection(unittest.TestCase):
    QUESTION = ('LR119-F0: [missing-primary-source] cite the primary source proving '
                'completion of the repair objective.')
    ANSWER = 'The source is docs/acceptance.md; its completion check reports 100 percent.'
    BAD_ANSWER = 'I do not know.'

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        write(self.root)
        self.state = self.root/'state'
        self.config = self.root/'telegram.env'
        self.config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n'); self.config.chmod(0o600)
        self.transport = FakeTransport()
        generation = patch.object(tg.Bridge, 'release_generation', return_value='a'*64)
        generation.start(); self.addCleanup(generation.stop)
        release_state = patch.object(tg, 'RELEASE_STATE', self.state)
        release_state.start(); self.addCleanup(release_state.stop)
        self.bridge = self.make()

    def make(self):
        return tg.Bridge(self.state, self.root/'ledger', self.root/'chain.tsv', self.root/'plan.json',
                         self.config, transport=self.transport, sleep=lambda _: None)

    def owner(self):
        return Owner(json.loads((self.root/'plan.json').read_text()), (self.root/'ledger').read_text,
                     (self.root/'chain.tsv').read_text, state=self.state)

    def ask_target(self):
        return self.bridge.ask(question_key('LR119-F0', self.QUESTION), self.QUESTION)

    def stored(self, request=None):
        data = self.bridge.load()
        if request is None:
            return next(iter(data['questions'].values()))
        return data['questions'][request['id']]

    def update(self, request, *, uid=10, answer=ANSWER, mid=80, reply_text=None,
               reply_id=None, chat=123, sender=123, reply_chat=123):
        q = self.stored(request)
        original = q['question'] if reply_text is None else reply_text
        return dict(update_id=uid, message=dict(message_id=mid,
            **{'from': {'id': sender}, 'chat': {'id': chat}, 'text': answer,
               'reply_to_message': {'message_id': q['message_id'] if reply_id is None else reply_id,
                                    'chat': {'id': reply_chat}, 'text': original}}))

    def deliver(self, update):
        self.transport.updates = [update]; self.bridge.poll_once()

    def edit_payloads(self):
        return [p for method, p in self.transport.calls if method == 'editMessageText']

    def ledger_receipts(self):
        from plan_owner import CHAIN
        plan = json.loads((self.root/'plan.json').read_text())
        return CHAIN.inventory((self.root/'ledger').read_text(), plan)

    def corrected(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        self.deliver(self.update(request, uid=11, mid=81, reply_text=displayed))
        return request, displayed, self.stored(request)

    def test_ordinary_answer_gets_no_correction_instruction_and_button_route_is_unchanged(self):
        question = 'S1: explain the ordinary question.'; request = self.bridge.ask('S1 ordinary', question)
        self.deliver(self.update(request, answer='A substantive ordinary answer.'))
        self.assertNotIn('صحّحه بالرد', self.edit_payloads()[-1]['text'])
        q = self.stored(request); self.assertEqual(q['status'], 'answered')
        self.assertEqual(len(self.ledger_receipts()), 15)
        button = self.bridge.ask('button route', 'S2 approve?')
        self.transport.updates = [{'update_id': 11, 'callback_query': {
            'id': 'cb11', 'from': {'id': 123}, 'data': 'ot:'+button['nonce']+':a',
            'message': {'message_id': button['message_id'], 'chat': {'id': 123}, 'text': button['question']}}}]
        self.bridge.poll_once()
        self.assertEqual(self.stored(button)['status'], 'answered')
        self.assertEqual(self.stored(button)['pending']['answer'], 'اعتمد')
        # Similar-looking free text stays on the ordinary route unless both its
        # exact identity and LR119-F0 key match the correction target.
        lookalike = 'LR119-F0: [missing-primary-source] ordinary but differently keyed question.'
        other = self.bridge.ask('not the required key', lookalike)
        self.deliver(self.update(other, uid=12, mid=101, answer='The primary source is docs/acceptance.md.'))
        self.assertNotIn('صحّحه بالرد', self.edit_payloads()[-1]['text'])
        refused = self.bridge.ask('ordinary refusal', 'S4: provide the requested detail.')
        self.deliver(self.update(refused, uid=13, mid=102, answer=''))
        self.assertEqual(self.stored(refused)['status'], 'sent')
        self.assertEqual(len(self.ledger_receipts()), 17)
        self.assertTrue(any('لم يُسجّل' in p.get('text', '')
                            for method, p in self.transport.calls if method == 'sendMessage'))

    def test_correction_instruction_binding_and_later_receipt_are_exact_and_preserved(self):
        request = self.ask_target(); original = self.update(request, answer=self.BAD_ANSWER)
        self.deliver(original)
        first = self.stored(request)
        self.assertEqual(first['status'], 'answered')
        self.assertEqual(len(self.ledger_receipts()), 15)
        first_receipt = copy.deepcopy(first['receipt'])
        identity = {key: first[key] for key in ('id', 'key', 'question', 'nonce', 'message_id', 'question_sha256')}
        edit = self.edit_payloads()[-1]
        instruction = 'إذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.'
        self.assertIn(instruction, edit['text'])
        self.assertEqual(hashlib.sha256(edit['text'].encode()).hexdigest(), first['correction_binding']['correction_text_sha256'])
        self.assertEqual(edit['message_id'], request['message_id'])
        correction = self.update(request, uid=11, answer=self.ANSWER, mid=81, reply_text=edit['text'])
        snapshots = []; save = self.bridge.save
        def capture(data):
            q = data['questions'][request['id']]
            if q.get('correction_used'):
                snapshots.append((q.get('correction_used'), q.get('correction_text_sha256')))
            return save(data)
        with patch.object(self.bridge, 'save', side_effect=capture):
            self.deliver(correction)
        corrected = self.stored(request)
        self.assertEqual({key: corrected[key] for key in identity}, identity)
        self.assertNotEqual(corrected['receipt'], first_receipt)
        self.assertTrue(corrected['correction_used'])
        self.assertEqual(corrected['correction_text_sha256'], hashlib.sha256(edit['text'].encode()).hexdigest())
        self.assertTrue(snapshots)
        self.assertTrue(all(used and digest == hashlib.sha256(edit['text'].encode()).hexdigest() for used, digest in snapshots))
        rows = self.ledger_receipts(); self.assertEqual(len(rows), 16)
        first_block = json.loads(rows[-2][4])
        self.assertEqual(first_block, first_receipt['block'])
        later_block = json.loads(rows[-1][4])
        self.assertIn('Answer verbatim: «'+self.ANSWER+'»', later_block)
        for block in (first_block, later_block):
            self.assertIn(' OWNER chat '+identity['key']+' ', block)
            self.assertIn(' question_sha256='+identity['question_sha256']+' Question: «'+identity['question']+'»', block)
        selected = answered_inputs('LR119-F0', dict(open_questions=[self.QUESTION], owner_instructions=[]), self.owner())
        # agreement_inputs deliberately leaves [missing-primary-source] questions open.
        # The corrected receipt is still the latest chained record for this key.
        self.assertEqual(selected['open_questions'], [self.QUESTION])
        self.assertEqual(selected['owner_instructions'], [])
        self.assertEqual(corrected['receipt']['block'], json.loads(rows[-1][4]))
        self.assertEqual(corrected['correction_used'], True); self.bridge = self.make()
        self.bridge.connect(); durable = self.stored(request)
        self.assertTrue(durable['correction_used'])
        self.assertEqual(durable['correction_text_sha256'], hashlib.sha256(edit['text'].encode()).hexdigest())
        with self.assertRaisesRegex(ValueError, 'already-answered'):
            self.bridge.typed_reply(self.bridge.load(), self.update(request, uid=12, mid=82, reply_text=edit['text']))
        data = self.bridge.load(); q = data['questions'][request['id']]
        q['notification_pending'] = True; q.pop('notified_text_sha256', None); self.bridge.save(data)
        self.transport.calls.clear(); self.bridge.poll_once()
        self.assertNotIn('صحّحه بالرد', self.edit_payloads()[-1]['text'])

    def test_nonmatching_reply_including_original_question_text_refuses_answered_question(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        edit = self.edit_payloads()[-1]['text']
        for uid, reply in ((11, self.QUESTION), (12, edit+' '), (13, 'other message')):
            with self.subTest(uid=uid):
                with self.assertRaisesRegex(ValueError, 'already-answered'):
                    self.bridge.typed_reply(self.bridge.load(), self.update(request, uid=uid, mid=80+uid, reply_text=reply))

    def test_corrected_receipt_verifies_and_edited_correction_archive_fails(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        self.deliver(self.update(request, uid=11, mid=81, reply_text=displayed))
        q = self.stored(request); ref = q['receipt']['reference']
        self.assertEqual(self.owner().block(ref), q['receipt']['block'])
        archive = self.state/'owner-telegram'/'11.json'; original = archive.read_bytes()
        edited = json.loads(original)
        edited['message']['reply_to_message']['text'] += ' edited'
        archive.write_text(json.dumps(edited, ensure_ascii=False, separators=(',', ':')))
        with self.assertRaisesRegex(ValueError, 'sha256 mismatch'):
            self.owner().block(ref)

    def test_correction_intent_and_consumption_marker_share_one_save(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']; update = self.update(request, uid=11, mid=81, reply_text=displayed)
        snapshots = []; save = self.bridge.save
        def crash_after_save(data):
            save(data)
            q = data['questions'][request['id']]
            if q.get('correction_used'):
                snapshots.append((q.get('status'), q.get('pending', {}).get('update_id')))
                raise RuntimeError('injected crash after atomic correction save')
        with patch.object(self.bridge, 'save', side_effect=crash_after_save):
            with self.assertRaisesRegex(RuntimeError, 'injected crash'):
                self.bridge.receive_updates([update])
        self.assertEqual(snapshots, [('recording', 11)])
        durable = self.stored(request); self.assertTrue(durable['correction_used'])
        self.assertEqual(durable['status'], 'recording')
        self.assertEqual(durable['pending']['update_id'], 11)

    def test_truncated_correction_digest_matches_exact_telegram_text(self):
        instruction = 'إذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.'
        question = self.QUESTION.replace('[missing-primary-source] ', '[missing-primary-source] '+instruction+' ')
        request = self.bridge.ask(question_key('LR119-F0', question), question)
        self.deliver(self.update(request, answer=self.BAD_ANSWER))
        q = self.stored(request)
        q['application_message'] = 'long diagnostic'; q['notification_pending'] = True
        q.pop('notified_text_sha256', None); q.pop('correction_binding', None)
        data = self.bridge.load(); data['questions'][request['id']] = q
        self.bridge.save(data)
        with patch.object(tg, 'result_message', return_value='x'*9000): self.bridge.dispatch_operations(wait=True)
        sent = self.edit_payloads()[-1]['text']
        pre = f"{question}\n\nتم تسجيل جوابك.\nسطر السجل {q['receipt']['line']}\n"+'x'*9000+'\n\n'+instruction
        truncated = pre.encode('utf-16-le')[:8192].decode('utf-16-le', errors='ignore')
        digest = hashlib.sha256(truncated.encode()).hexdigest()
        self.assertEqual(sent, truncated)
        self.assertEqual(self.stored(request)['correction_binding']['correction_text_sha256'], digest)
        self.assertNotEqual(digest, hashlib.sha256(pre.encode()).hexdigest())

    def test_owner_channel_rejects_forged_correction_archives(self):
        import owner_channel
        request, displayed, q = self.corrected(); block = q['receipt']['block']; rows = self.ledger_receipts()
        owner_channel.require(block, rows, state=self.state)
        store = self.state/'owner-telegram-state.json'; archive_dir = self.state/'owner-telegram'
        archive = archive_dir/'11.json'; original_state = json.loads(store.read_text())
        original_archive_raw = archive.read_bytes(); original_archive = json.loads(archive.read_text())
        cases = ('update id', 'correction used', 'instruction', 'receipt block', 'text hash')
        for case in cases:
            with self.subTest(case=case):
                state = copy.deepcopy(original_state); data = copy.deepcopy(original_archive)
                candidate = block; saved_uid = 11
                if case == 'update id':
                    saved_uid = 12; data['update_id'] = saved_uid
                elif case == 'correction used':
                    state['questions'][request['id']]['correction_used'] = False
                elif case == 'instruction':
                    text = displayed.replace('\n\nإذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.', '')
                    data['message']['reply_to_message']['text'] = text
                    digest = hashlib.sha256(text.encode()).hexdigest(); q = state['questions'][request['id']]
                    q['correction_text_sha256'] = digest; q['correction_binding']['correction_text_sha256'] = digest
                elif case == 'text hash':
                    data['message']['reply_to_message']['text'] += ' forged'
                if case in ('update id', 'instruction', 'text hash'):
                    raw = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode()
                    candidate = candidate.replace('update_id=11', f'update_id={saved_uid}')
                    marker = re.search(r'raw_sha256=[0-9a-f]{64}', candidate).group()
                    candidate = candidate.replace(marker, 'raw_sha256='+hashlib.sha256(raw).hexdigest())
                    archive_path = archive_dir/f'{saved_uid}.json'; archive_path.write_bytes(raw); archive_path.chmod(0o600)
                    state['questions'][request['id']]['receipt']['block'] = candidate
                if case == 'receipt block':
                    state['questions'][request['id']]['receipt']['block'] += ' forged'
                store.write_text(json.dumps(state, ensure_ascii=False))
                with self.assertRaises(ValueError):
                    owner_channel.require(candidate, rows, state=self.state)
                store.write_text(json.dumps(original_state, ensure_ascii=False))
                for path in archive_dir.glob('*.json'): path.unlink()
                archive.write_bytes(original_archive_raw); archive.chmod(0o600)

    def test_predeploy_answered_target_gets_one_correction_recovery_edit(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        data = self.bridge.load(); q = data['questions'][request['id']]
        q.pop('correction_binding'); q['notification_pending'] = False
        q.pop('notified_text_sha256', None); self.bridge.save(data)
        before = len(self.edit_payloads())
        self.bridge.dispatch_operations(wait=True)
        after = self.edit_payloads()
        self.assertEqual(len(after), before+1)
        self.assertIn('صحّحه بالرد', after[-1]['text'])
        q = self.stored(request)
        self.assertTrue(q['correction_binding'])
        self.assertFalse(q['notification_pending'])
        self.bridge.dispatch_operations(wait=True)
        self.assertEqual(len(self.edit_payloads()), before+1)

    def test_notification_retry_keeps_bound_correction_instruction(self):
        request = self.ask_target()
        transport = self.transport
        def fail_ack(method, payload):
            if method == 'sendMessage' and payload.get('text') == 'تم تسجيل جوابك.':
                raise tg.Refused('injected acknowledgement failure')
            return transport(method, payload)
        self.bridge.injected_transport = fail_ack
        with patch.object(self.bridge, 'dispatch_operations'):
            self.deliver(self.update(request, answer=self.BAD_ANSWER))
        self.bridge.run_operation('questions', request['id'])
        self.bridge.transport = transport
        self.assertTrue(self.stored(request)['notification_pending'])
        self.bridge.notify(self.bridge.load(), self.stored(request))
        self.assertEqual(len(self.edit_payloads()), 1)
        self.assertIn('صحّحه بالرد', self.edit_payloads()[0]['text'])

    def test_stale_notification_worker_cannot_overwrite_correction_recording(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        data = self.bridge.load(); q = data['questions'][request['id']]
        q['text_ack_pending'] = True; q['notification_pending'] = True; self.bridge.save(data)
        entered, release = threading.Event(), threading.Event()
        transport = self.transport
        def paused(method, payload):
            if method == 'sendMessage' and payload.get('text') == 'تم تسجيل جوابك.':
                entered.set(); release.wait(5)
            return transport(method, payload)
        self.bridge.transport = paused
        worker = threading.Thread(target=self.bridge.run_operation, args=('questions', request['id']))
        worker.start(); self.assertTrue(entered.wait(5))
        self.bridge.receive_updates([self.update(request, uid=11, mid=81, reply_text=displayed)])
        release.set(); worker.join(5)
        self.assertFalse(worker.is_alive()); durable = self.stored(request)
        self.assertEqual(durable['status'], 'recording')
        self.assertTrue(durable['correction_used'])
        self.assertEqual(durable['pending']['update_id'], 11)

    def test_correction_resets_and_re_echoes_receipt_checkpoint(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        before = self.stored(request)
        self.assertTrue(before.get('checkpoint_recorded'))
        with patch.object(self.bridge, 'echo_checkpoint', wraps=self.bridge.echo_checkpoint) as echo:
            self.deliver(self.update(request, uid=11, mid=81, reply_text=displayed))
        self.assertEqual(echo.call_count, 1)
        q = self.stored(request); rows = self.ledger_receipts()
        self.assertTrue(q['checkpoint_recorded']); self.assertEqual(q['echo']['head'], rows[-1][3])

    def test_correction_binding_rejects_identity_digest_replay_and_question_kind_mismatches(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        cases = [
            ('wrong owner', dict(sender=999)), ('wrong chat', dict(chat=999)),
            ('wrong reply chat', dict(reply_chat=999)),
            ('wrong message id', dict(reply_id=request['message_id']+1)),
            ('displayed text digest', dict(reply_text=displayed+' ')), ('replay', dict(uid=10, mid=80)),
        ]
        for name, changes in cases:
            with self.subTest(case=name):
                fields = dict(uid=20, mid=90, reply_text=displayed); fields.update(changes)
                candidate = self.update(request, **fields)
                with self.assertRaises(ValueError): self.bridge.typed_reply(self.bridge.load(), candidate)
        data = self.bridge.load(); q = data['questions'][request['id']]
        original_q = copy.deepcopy(q)
        cases = (
            ('binding chat', lambda q: q['correction_binding'].__setitem__('chat_id', 999)),
            ('question digest', lambda q: q.__setitem__('question_sha256', '0'*64)),
            ('binding digest', lambda q: q['correction_binding'].__setitem__('question_sha256', 'f'*64)),
            ('question and binding digest', lambda q: (q.__setitem__('question_sha256', 'e'*64),
                q['correction_binding'].__setitem__('question_sha256', 'e'*64))),
            ('binding id', lambda q: q['correction_binding'].__setitem__('id', 'other-question')),
            ('binding key', lambda q: q['correction_binding'].__setitem__('key', 'other-key')),
        )
        for number, (name, mutate) in enumerate(cases, 21):
            with self.subTest(case=name):
                data = self.bridge.load()
                data['questions'][request['id']] = copy.deepcopy(original_q)
                self.bridge.save(data)
                data = self.bridge.load(); mutate(data['questions'][request['id']])
                self.bridge.save(data)
                with self.assertRaisesRegex(ValueError, 'already-answered'):
                    self.bridge.typed_reply(self.bridge.load(), self.update(
                        request, uid=number, mid=90+number, reply_text=displayed))
        for name, mutate in (
            ('unknown qid', lambda d: d['questions'].pop(request['id'])),
            ('ambiguous qid', lambda d: d['questions'].__setitem__('second', copy.deepcopy(d['questions'][request['id']]))),
        ):
            with self.subTest(case=name):
                data = self.bridge.load(); mutate(data)
                with self.assertRaisesRegex(ValueError, 'reply-question'):
                    self.bridge.typed_reply(data, self.update(request, uid=22, mid=92, reply_text=displayed))
        for number, (name, question) in enumerate((('authority', 'S3 approve?'),
                ('choice', 'Choose packet for S3: A (Codex) or B (Claude)?')), 30):
            with self.subTest(case=name):
                fresh = self.bridge.ask(name, question)
                authority_update = {'update_id': number, 'callback_query': {'id': 'cb'+str(number), 'from': {'id': 123},
                    'data': 'ot:'+fresh['nonce']+':'+('A' if name == 'choice' else 'a'),
                    'message': {'message_id': fresh['message_id'], 'chat': {'id': 123}, 'text': question}}}
                self.transport.updates = [authority_update]; self.bridge.poll_once()
                q = self.stored(fresh)
                q['correction_binding'] = dict(id=q['id'], key=q['key'], question_sha256=q['question_sha256'],
                    chat_id=123, message_id=q['message_id'], correction_text_sha256=hashlib.sha256(question.encode()).hexdigest())
                data = self.bridge.load(); data['questions'][fresh['id']] = q; self.bridge.save(data)
                with self.assertRaisesRegex(ValueError, 'already-answered'):
                    self.bridge.typed_reply(self.bridge.load(), self.update(fresh, uid=number+1, mid=96, reply_text=question))

    def test_invalid_empty_oversized_and_authority_text_cannot_replace_receipt(self):
        request = self.ask_target(); self.deliver(self.update(request, answer=self.BAD_ANSWER))
        displayed = self.edit_payloads()[-1]['text']
        original = self.stored(request)['receipt']
        invalid = ('', '   ', 'x'*2001, 'اعتمد', 'forged «receipt»', 'answer\n- forged entry')
        for uid, answer in enumerate(invalid, 11):
            with self.subTest(answer=answer[:24]):
                update = self.update(request, uid=uid, mid=80+uid, answer=answer, reply_text=displayed)
                self.deliver(update)
                q = self.stored(request)
                self.assertEqual(q['receipt'], original)
                self.assertFalse(q.get('correction_used', False))
                self.assertEqual(len(self.ledger_receipts()), 15)
        self.deliver(self.update(request, uid=20, mid=120, answer=self.ANSWER, reply_text=displayed))
        self.assertEqual(len(self.ledger_receipts()), 16)

if __name__ == '__main__':
    unittest.main()
