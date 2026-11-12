"""Arabic presentation must never broaden the canonical receipt contract."""
from pathlib import Path
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from owner_channel import TEXT_REPLY_HINT, question_message_matches, text_answer
from owner_telegram import arabic_explanation


class OwnerChannel(unittest.TestCase):
    def test_arabic_wrappers_are_not_canonical_question_evidence(self):
        for question in (
                'Continue repairs for Khalid9814/baloot-platform #1726 after checkpoint=10 for 3 additional rounds?',
                'Add to EXPECTED_FILES for Khalid9814/baloot-platform #1726: ["scripts/a.py"]?',
                'LR119-F0: what measurable acceptance establishes completion?'):
            with self.subTest(question=question):
                self.assertTrue(question_message_matches(question, question))
                explanation = arabic_explanation(question)
                for text in (explanation, explanation+'\n'+question, question+' ', question+'\n'+explanation):
                    self.assertFalse(question_message_matches(question, text))

    def test_only_legacy_free_text_hint_is_accepted_beside_exact_bytes(self):
        free = 'LR119-F0: what measurable acceptance establishes completion?'
        self.assertTrue(question_message_matches(free, free+'\n\n'+TEXT_REPLY_HINT))
        closed = 'S1 approve?'
        self.assertFalse(question_message_matches(closed, closed+'\n\n'+TEXT_REPLY_HINT))

    def test_answer_remains_verbatim_without_presentation_text(self):
        question = 'LR119-F0: what measurable acceptance establishes completion?'
        answer = '  تحقق docs/acceptance.md بنسبة 100%  '
        self.assertEqual(text_answer('LR119-F0', question, answer), answer)


if __name__ == '__main__': unittest.main()
