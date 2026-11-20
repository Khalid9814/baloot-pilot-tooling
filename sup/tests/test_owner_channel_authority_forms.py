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

    def test_squash_form_matches_exactly_the_prep_contract_and_nothing_wider(self):
        # prep.sh builds the canonical squash question and its consumer requires a
        # 40-hex head; the classifier must not offer buttons for anything wider.
        prep = (Path(__file__).resolve().parents[2]/'prep.sh').read_text()
        self.assertIn("question = f'Squash published history for {repo} #{pr} head={binding}?'", prep)
        canonical = 'Squash published history for Khalid9814/baloot-platform #7 head='+'a'*40+'?'
        self.assertEqual(callback_answers(canonical), {'a': 'اعتمد', 'r': 'لا'})
        with self.assertRaisesRegex(ValueError, 'typed authority'):
            text_answer('SQUASH', canonical, 'اعتمد')
        for near in ('Squash published history for Khalid9814/baloot-platform #7 head='+'a'*41+'?',
                     'Squash published history for Khalid9814/baloot-platform #7 head='+'a'*64+'?',
                     'Squash published history for Khalid9814/baloot-platform #7 head='+'a'*39+'?',
                     'Squash published history for ../.. #7 head='+'a'*40+'?',
                     'Squash published history for ./x #7 head='+'a'*40+'?',
                     'Squash published history for .hidden/repo #7 head='+'a'*40+'?',
                     'Squash published history for Khalid9814/baloot-platform #07 head='+'a'*40+'?',
                     'Squash published history for Khalid9814/baloot-platform #7 head='+'A'*40+'?'):
            with self.subTest(near=near):
                self.assertEqual(callback_answers(near), {})

    def test_github_form_offers_only_the_two_closed_answers(self):
        question = 'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟'
        self.assertEqual(set(callback_answers(question).values()), {'اعتمد', 'لا'})
        for near in ('توافق على تعديل .github في #7 head=aaaaaaaaaaa diff=bbbbbbbbbbbb؟',
                     'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb?',
                     'توافق على تعديل .github في #7 head=aaaaaaaaaaaa diff=bbbbbbbbbbbb؟ extra'):
            with self.subTest(near=near):
                self.assertEqual(callback_answers(near), {})

if __name__ == '__main__':
    unittest.main()
