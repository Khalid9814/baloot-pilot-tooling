"""Agent-authored clarification state and consumer regressions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_inputs
import owner_telegram
from owner_telegram_parts import clarification


class FakeTransport:
    def __init__(self):
        self.calls = []

    def __call__(self, method, payload):
        self.calls.append((method, payload))
        if method == 'sendMessage':
            return dict(message_id=71, chat=dict(id=123), text=payload['text'])
        return []


class Clarification(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def owner_answer(self, key, question, answer, line):
        block = ('- 2026-11-25T00:00:00Z OWNER chat ' + key +
                 ' TELEGRAM update_id=' + str(line) + ' message_id=' + str(line + 70) +
                 ' from=123 raw_sha256=' + 'a' * 64 + ' question_sha256=' +
                 hashlib.sha256(question.encode()).hexdigest() +
                 ' Question: «' + question + '» Answer verbatim: «' + answer + '»')
        reference = 'ledger:2026-11-25T00:00:00Z#L' + str(line)

        class Owner:
            read_file = None

            def blocks(inner):
                return [(str(line) + '-' + str(line), block)]

            def block(inner, requested):
                if requested != reference:
                    raise ValueError('wrong receipt')
                return block

        Owner.state = self.root
        return Owner(), block, reference

    def bridge_with_parent(self):
        state = self.root / 'state'
        config = self.root / 'telegram.env'
        config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        config.chmod(0o600)
        transport = FakeTransport()
        bridge = owner_telegram.Bridge(state, self.root / 'ledger', self.root / 'chain',
                                       self.root / 'plan', config, transport=transport)
        question = 'أرسل المصدر المحدد؟'
        key = agreement_inputs.question_key('S1', question)
        question_id = hashlib.sha256(key.encode()).hexdigest()
        block = ('2026-11-25T00:00:00Z OWNER chat ' + key +
                 ' TELEGRAM update_id=1 message_id=70 from=123 raw_sha256=' + 'a' * 64 +
                 ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest() +
                 ' Question: «' + question + '» Answer verbatim: «المصدر في الملف المحدد»')
        parent = dict(id=question_id, key=key, question=question,
                      question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                      status='answered', pending=dict(kind='text'),
                      receipt=dict(reference='ledger:2026-11-25T00:00:00Z#L1', line=1, block=block),
                      chat_id=123, message_id=70)
        bridge.save(dict(offset=0, questions={question_id: parent}))
        return bridge, transport, question_id, parent, block

    def test_agent_cli_clarifies_already_answered_parent(self):
        bridge, _, question_id, parent, block = self.bridge_with_parent()
        env = dict(os.environ)
        env.pop('BALOOT_HOST', None)
        entry = SUP / 'owner-ask.sh'
        refused = subprocess.run(['bash', str(entry), 'clarify', question_id, 'ما المعيار المحدد؟'],
                                 env=env, capture_output=True, timeout=60)
        self.assertEqual(refused.returncode, 1)
        prior = dict(parent)
        with patch('plan_owner.Owner.block', return_value=block):
            binding = clarification.request(bridge, question_id, 'ما المعيار المحدد؟')
        saved = bridge.load()['questions'][question_id]
        self.assertEqual(saved['status'], 'answered')
        self.assertEqual(saved['receipt'], prior['receipt'])
        self.assertEqual(saved['question_sha256'], prior['question_sha256'])
        self.assertNotEqual(binding['child_key'], parent['key'])
        self.assertFalse(binding['audit_needed'])
        with patch('plan_owner.Owner.block', return_value=block):
            self.assertEqual(clarification.request(bridge, question_id, 'ما المعيار المحدد؟'), binding)
        audit = (bridge.state / 'owner-telegram.audit.jsonl').read_text()
        self.assertIn('clarification-requested', audit)
        self.assertNotIn('ما المعيار المحدد؟', audit)

    def test_clarification_request_auth_parent_and_text_fail_closed(self):
        self.assertFalse(clarification.arabic_line('Please explain'))
        self.assertFalse(clarification.arabic_line('سطر أول\nسطر ثان'))
        self.assertFalse(clarification.arabic_line('😀' * 501))
        self.assertTrue(clarification.arabic_line('ما الدليل؟'))

    def test_parent_answer_is_never_consumed_after_clarification(self):
        question = 'Need a measured source?'
        key = agreement_inputs.question_key('S1', question)
        owner, block, reference = self.owner_answer(key, question, 'the old answer', 1)
        child_question = clarification.child_question(dict(question=question), 'ما المعيار؟')
        parent = dict(id='parent-id', key=key, question=question, status='answered',
                      receipt=dict(reference=reference), clarification=dict(
                          parent_id='parent-id', parent_key=key, parent_question=question,
                          parent_question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                          parent_receipt=reference, child_key='child-key',
                          child_question=child_question,
                          child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest(),
                          child_delivery='pending'))
        (self.root / 'owner-telegram-state.json').write_text(json.dumps(
            dict(questions={'parent': parent})))
        manifest = dict(open_questions=[question],
                        owner_instructions=[dict(source=reference, verbatim=block)])
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [question])
        self.assertEqual(result['owner_instructions'], [])

    def test_substantive_parent_answer_still_consumes(self):
        question = 'Need a measured source?'
        key = agreement_inputs.question_key('S1', question)
        owner, block, reference = self.owner_answer(key, question, 'the measured source', 1)
        result = agreement_inputs.answered_inputs('S1', dict(
            open_questions=[question], owner_instructions=[]), owner)
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source=reference, verbatim=block)])

    def test_child_answer_binds_to_parent_and_is_consumed(self):
        question = 'Need a measured source?'
        key = agreement_inputs.question_key('S1', question)
        child_question = clarification.child_question(dict(question=question), 'ما النتيجة؟')
        child_key = 'clarification-child-key'
        owner, block, child_reference = self.owner_answer(
            child_key, child_question, 'النتيجة 42', 2)
        parent_reference = 'ledger:2026-11-24T00:00:00Z#L1'
        binding = dict(parent_id='parent-id', parent_key=key, parent_question=question,
                       parent_question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                       parent_receipt=parent_reference, child_key=child_key,
                       child_question=child_question,
                       child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest(),
                       child_delivery='sent')
        parent = dict(id='parent-id', key=key, question=question, status='answered',
                      receipt=dict(reference=parent_reference), clarification=binding)
        child = dict(id='child-id', key=child_key, question=child_question, status='answered',
                     receipt=dict(reference=child_reference))
        (self.root / 'owner-telegram-state.json').write_text(json.dumps(
            dict(questions={'parent': parent, 'child': child})))
        result = agreement_inputs.answered_inputs('S1', dict(
            open_questions=[question], owner_instructions=[]), owner)
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source=child_reference, verbatim=block)])

    def test_child_dispatch_order_lock_and_recovery(self):
        bridge, transport, question_id, _, block = self.bridge_with_parent()
        with patch('plan_owner.Owner.block', return_value=block):
            clarification.request(bridge, question_id, 'ما المصدر؟')
        clarification.dispatch(bridge)
        data = bridge.load()
        parent = data['questions'][question_id]
        rendered = parent['clarification']['child_question']
        self.assertLessEqual(len(rendered.encode('utf-16-le')) // 2, 3900)
        self.assertEqual(parent['clarification']['child_delivery'], 'sent')
        self.assertEqual(len([call for call in transport.calls if call[0] == 'sendMessage' and
                              call[1].get('text') == rendered]), 1)

    def test_child_correction_offer_and_single_use(self):
        from owner_telegram_parts import correction
        bridge, _, question_id, parent, _ = self.bridge_with_parent()
        bridge.chat = 123
        child_question = clarification.child_question(parent, 'ما معيار النجاح؟')
        child_key = 'child-key'
        binding = dict(parent_id=question_id, parent_question_sha256=parent['question_sha256'],
                       child_key=child_key, child_question=child_question,
                       child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest())
        data = bridge.load()
        stored_parent = data['questions'][question_id]
        stored_parent['clarification'] = dict(binding, child_delivery='sent')
        bridge.save(data)
        q = dict(id='child-id', key=child_key, question=child_question,
                 question_sha256=binding['child_question_sha256'], status='answered',
                 pending=dict(kind='text', answer='No usable Arabic evidence'),
                 receipt=dict(reference='ledger:2026-11-25T00:00:00Z#L2'),
                 clarification_parent=binding, message_id=71, chat_id=123)
        self.assertTrue(correction.recovery_eligible(bridge, q))
        self.assertTrue(correction.unusable(bridge, q))
        q['pending']['answer'] = 'الإجابة غير صالحة'
        self.assertFalse(correction.unusable(bridge, q))
        q['pending']['answer'] = 'No usable Arabic evidence'
        sent = child_question + '\n\n' + correction.INSTRUCTION
        q['correction_binding'] = correction.binding(bridge, q, sent)
        reply = dict(message_id=71, chat=dict(id=123), text=sent)
        self.assertTrue(correction.accepts(bridge, q, reply, sent))
        q['correction_used'] = True
        self.assertFalse(correction.accepts(bridge, q, reply, sent))
        self.assertFalse(correction.target(dict(pending=dict(kind='text'), question='plain')))

    def test_existing_keyboard_and_no_markup_contracts(self):
        from owner_telegram import callback_answers
        question = 'سؤال توضيح للسؤال الأصلي “Q”: ما الدليل؟ أجب عن سؤال التوضيح في سطر واحد.'
        self.assertEqual(callback_answers(question), {})

    def test_agent_followup_template_arabic_bounds_and_canonical_bytes(self):
        original = 'A' * 1401
        rendered = clarification.child_question(dict(question=original), 'ما المصدر؟')
        self.assertTrue(rendered.startswith('سؤال توضيح للسؤال الأصلي “' + original[:1400] + '…”'))
        self.assertTrue(clarification.arabic_line('ما المصدر؟'))
        self.assertFalse(clarification.arabic_line('No Arabic'))
        self.assertEqual(hashlib.sha256(original.encode()).hexdigest(),
                         hashlib.sha256(('A' * 1401).encode()).hexdigest())


if __name__ == '__main__':
    unittest.main()
