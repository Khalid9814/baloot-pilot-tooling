"""Bound, target-only correction contract for the A3-07 owner question."""
import hashlib
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agreement_inputs import question_key
from owner_telegram_parts import correction


class CorrectionContract(unittest.TestCase):
    def setUp(self):
        self.question = 'LR119-F0: [missing-primary-source] cite the primary source proving completion.'
        self.q = dict(id='qid-1', key=question_key('LR119-F0', self.question), question=self.question,
                      question_sha256=hashlib.sha256(self.question.encode()).hexdigest(),
                      chat_id=123, message_id=71, status='answered', correction_used=False,
                      pending=dict(kind='text'))
        self.bridge = SimpleNamespace(chat=123, _owner_api=SimpleNamespace(
            Refused=ValueError, callback_answers=lambda text: False))
        self.sent = self.question+'\n\nتم تسجيل جوابك.\nسطر السجل 1\n\n'+correction.INSTRUCTION

    def test_instruction_and_displayed_text_digest_are_exact(self):
        self.assertEqual(correction.INSTRUCTION, 'إذا كان ردك السابق غير صالح، صحّحه بالرد على هذه الرسالة.')
        self.assertEqual(hashlib.sha256(correction.INSTRUCTION.encode()).hexdigest(),
                         'e16f17e7bfd3b92e64b8e27a74f0aa8bcfadaf36501280d0ba1eb82f5cb16f53')
        binding = correction.binding(self.bridge, self.q, self.sent)
        self.assertEqual(binding['correction_text_sha256'], hashlib.sha256(self.sent.encode()).hexdigest())

    def test_target_requires_exact_lr119_question_key_and_free_text_kind(self):
        self.assertTrue(correction.target(self.q))
        self.assertFalse(correction.target(dict(self.q, key='ordinary free text')))
        self.assertFalse(correction.target(dict(self.q, pending=dict(kind='button'))))

    def test_only_exact_bound_message_and_identity_is_accepted_once(self):
        self.q['correction_binding'] = correction.binding(self.bridge, self.q, self.sent)
        reply = dict(message_id=71, chat=dict(id=123), text=self.sent)
        self.assertTrue(correction.accepts(self.bridge, self.q, reply, self.sent))
        self.assertFalse(correction.accepts(self.bridge, self.q, dict(reply, message_id=72), self.sent))
        self.assertFalse(correction.accepts(self.bridge, self.q, reply, self.sent+' '))
        self.q['correction_used'] = True
        self.assertFalse(correction.accepts(self.bridge, self.q, reply, self.sent))


if __name__ == '__main__':
    unittest.main()
