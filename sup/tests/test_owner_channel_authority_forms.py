"""Canonical authority prompts get buttons without gaining authority themselves."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from owner_channel import callback_answers, question_message_matches, text_answer
from owner_telegram import arabic_explanation


class AuthorityForms(unittest.TestCase):
    def test_github_question_is_bound_and_button_presented(self):
        question = 'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟'
        self.assertEqual(callback_answers(question), {'a': 'اعتمد', 'r': 'لا'})
        self.assertTrue(question_message_matches(question, question))
        explanation = arabic_explanation(question)
        self.assertIn('«اعتمد»', explanation)
        self.assertIn('لا يمنح إذنًا', explanation)
        with self.assertRaisesRegex(ValueError, 'typed authority'):
            text_answer('GITHUB-APPROVAL', question, 'اعتمد')
        for malformed in (
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa؟',
            'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb? ',
            'توافق على تعديل .github في #07 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟',
        ):
            self.assertEqual(callback_answers(malformed), {})

    def test_squash_question_gets_bound_buttons_and_typed_answer_is_refused(self):
        question = 'Squash published history for owner/repo #7 head=' + 'a' * 40 + '?'
        self.assertEqual(callback_answers(question), {'a': 'اعتمد', 'r': 'لا'})
        self.assertTrue(question_message_matches(question, question))
        self.assertIn('«لا»', arabic_explanation(question))
        with self.assertRaisesRegex(ValueError, 'typed authority'):
            text_answer('squash-7', question, 'اعتمد')
        for question in ('', 'Squash published history for owner/repo #7?',
                         'Unrelated action?', 'Squash published history for owner/repo #7 head='+'a'*40+'!'):
            self.assertEqual(callback_answers(question), {})
            self.assertFalse(question_message_matches(question, None))
            self.assertFalse(question_message_matches(question, ''))

    def test_classification_does_not_replace_exact_authority_consumer(self):
        # The classifier only exposes callback affordances. The consumer remains
        # the existing full-binding exact verifier exercised by admission tests.
        from plan_owner import Owner
        self.assertTrue(callable(Owner.exact))


if __name__ == '__main__':
    unittest.main()
