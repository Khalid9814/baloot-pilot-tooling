"""Canonical owner answer forms preserve the channel's existing contract."""
from pathlib import Path
import sys
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from owner_channel import callback_answers, question_message_matches, text_answer


AUTHORITY = {'a': 'اعتمد', 'r': 'لا'}


class OwnerAnswerRegistry(unittest.TestCase):
    def test_packet_choice_maps_exactly(self):
        self.assertEqual(callback_answers('Choose packet for task-7: A (Codex) or B (Claude)?'),
                         {'A': 'A', 'B': 'B'})
        for malformed in (
            'Choose packet for -task: A (Codex) or B (Claude)?',
            'Choose packet for task@bad: A (Codex) or B (Claude)?',
            'Choose packet for task: A (Codex) or B (Claude)!',
            'Choose packet for task: A (codex) or B (Claude)?',
        ):
            with self.subTest(malformed=malformed):
                self.assertEqual(callback_answers(malformed), {})

    def test_github_authority_form_maps_only_closed_answers(self):
        question = 'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟'
        self.assertEqual(callback_answers(question), AUTHORITY)
        self.assertTrue(question_message_matches(question, question))
        self.assertFalse(question_message_matches(question, question + '\n\nرُدّ على هذه الرسالة بنص جوابك'))
        for malformed in (
            'توافق على تعديل .github في #7 head=aaaaaaaaaaa diff=bbbbbbbbbbbb؟',
            'توافق على تعديل .github في #07 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb?',
            'توافق على تعديل xgithub في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟',
            'توافق على تعديل .github في #7 head=AAAAAAAAAAAA diff=bbbbbbbbbbbb؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaaa diff=bbbbbbbbbbbb؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=BBBBBBBBBBBB؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbb؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbbb؟',
            question + ' extra',
        ):
            with self.subTest(malformed=malformed):
                self.assertEqual(callback_answers(malformed), {})

    def test_squash_form_requires_exact_head_length(self):
        for length, expected in ((39, {}), (40, AUTHORITY), (41, {})):
            question = 'Squash published history for owner/repo #7 head=' + 'a' * length + '?'
            with self.subTest(length=length):
                self.assertEqual(callback_answers(question), expected)
        self.assertEqual(callback_answers(
            'Squash published history for owner/repo #07 head=' + 'a' * 40 + '?'), {})
        self.assertEqual(callback_answers(
            'Squash published history for owner/repo #7 head=' + 'a' * 40 + '!'), {})
        for malformed in (
            'Squash published history for owner/repo #07 head=' + 'a' * 40 + '?',
            'Squash published history for //repo #7 head=' + 'a' * 40 + '?',
            'Squash published history for owner@/repo #7 head=' + 'a' * 40 + '?',
            'Squash published history for owner/@repo #7 head=' + 'a' * 40 + '?',
            'Squash published history for owner/repo@ #7 head=' + 'a' * 40 + '?',
            'Squash published history for owner/repo #7 head=' + 'A' * 40 + '?',
            'Squash published history for owner/repo #7 head=' + 'g' * 40 + '?',
        ):
            with self.subTest(malformed=malformed):
                self.assertEqual(callback_answers(malformed), {})

    def test_each_closed_question_family_keeps_its_mapping(self):
        families = (
            ('Approve', 'Approve change?', 'Approve x؟'),
            ('Authorize', 'Authorize change?', 'Authorize x؟'),
            ('Add to EXPECTED_FILES', 'Add to EXPECTED_FILES for change?',
             'Add to EXPECTED_FILES for x؟'),
            ('Continue repairs', 'Continue repairs for change?', 'Continue repairs for x؟'),
            ('Merge', 'Merge #7?', 'Merge #x؟'),
            ('تدمج', 'تدمج #7؟', 'تدمج #x؟'),
            ('approve action', 'GITHUB-APPROVAL approve?', None),
            ('authorize action', 'GITHUB-APPROVAL authorize action?', None),
        )
        for family, question, arabic_question in families:
            with self.subTest(family=family):
                self.assertEqual(callback_answers(question), AUTHORITY)
                if arabic_question is not None:
                    self.assertEqual(callback_answers(arabic_question), AUTHORITY)

    def test_closed_question_families_require_nonempty_single_line_bodies(self):
        for prefix, suffix in (
            ('Approve ', '?'),
            ('Authorize ', '?'),
            ('Add to EXPECTED_FILES for ', '?'),
            ('Continue repairs for ', '?'),
            ('Merge #', '?'),
            ('تدمج #', '؟'),
        ):
            with self.subTest(prefix=prefix):
                self.assertEqual(callback_answers(prefix + suffix), {})
                self.assertEqual(callback_answers(prefix + 'x\ny' + suffix), {})

    def test_newline_semantics_match_current_main(self):
        self.assertEqual(callback_answers('Question line one\nline two؟ (نعم / لا)'), AUTHORITY)
        self.assertEqual(callback_answers('؟ (نعم / لا)'), AUTHORITY)
        self.assertEqual(callback_answers('Approve x\ny?'), {})
        for malformed in (
            'Question line one؟ (نعم/لا)',
            'Question line one? (نعم / لا)',
            'Question line one؟ (نعم / لا) extra',
        ):
            with self.subTest(malformed=malformed):
                self.assertEqual(callback_answers(malformed), {})

    def test_callback_answers_returns_fresh_dict(self):
        question = 'Approve change?'
        first = callback_answers(question)
        first['a'] = 'changed'
        self.assertEqual(callback_answers(question), AUTHORITY)

    def test_informational_and_malformed_questions_stay_untyped(self):
        for question in ('Could you review this?', 'ordinary informational question', '',
                         'Approve ?', 'Approve change? extra', 'GITHUB+APPROVAL approve?',
                         '-GITHUB approve?', 'GITHUB-APPROVAL APPROVE?'):
            with self.subTest(question=question):
                self.assertEqual(callback_answers(question), {})
        self.assertTrue(question_message_matches('Could you review this?',
                                                 'Could you review this?\n\nرُدّ على هذه الرسالة بنص جوابك'))

    def test_typed_authority_refusal_keeps_exact_reason(self):
        questions = (
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟',
            'Squash published history for owner/repo #7 head=' + 'a' * 40 + '?',
        )
        for question in questions:
            with self.subTest(question=question):
                with self.assertRaises(ValueError) as caught:
                    text_answer('approval', question, 'اعتمد')
                self.assertEqual(str(caught.exception), 'typed authority/choice answer refused')

    def test_typed_informational_acknowledgement_keeps_exact_reason(self):
        with self.assertRaises(ValueError) as caught:
            text_answer('question', 'Could you review this?', 'ok')
        self.assertEqual(str(caught.exception), 'typed conversational answer refused')


if __name__ == '__main__':
    unittest.main()
