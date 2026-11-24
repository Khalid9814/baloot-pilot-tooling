"""Exact GitHub owner approval application regressions."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_telegram as telegram


class GitHubApplierTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__('shutil').rmtree(self.root, ignore_errors=True))
        self.state = self.root/'state'
        self.bridge = telegram.Bridge(self.state, self.root/'ledger', self.root/'chain', self.root/'plan')

    def question(self):
        return 'توافق على تعديل .github في #7 head=' + 'a'*12 + ' diff=' + 'b'*12 + '؟'

    def test_exact_github_question_selects_registered_handler(self):
        fields = telegram.github_approval_question(self.question())
        self.assertEqual(fields, dict(pr=7, head_prefix='a'*12, diff_prefix='b'*12))
        self.assertIn((telegram.github_approval_question, 'apply_github_approval'), telegram.APPLIERS)

    def test_noncanonical_question_is_not_an_applier(self):
        self.assertIsNone(telegram.github_approval_question(self.question().replace('head=', 'HEAD=')))
        self.assertIsNone(telegram.github_approval_question('تدمج #7 head='+'a'*12+'؟'))

    def test_nonaffirmative_callback_refuses(self):
        fields = telegram.github_approval_question(self.question())
        with self.assertRaisesRegex(telegram.Refused, 'GitHub approval requires the exact affirmative button'):
            self.bridge.apply_github_approval({}, {'pending': {'answer': 'لا'}}, fields)

    def test_attempt_key_must_bind_active_reservation(self):
        fields = telegram.github_approval_question(self.question())
        q = {'key': 'bad', 'pending': {'answer': 'اعتمد'},
             'receipt': {'reference': 'ledger:2026-11-24T12:00:00Z#L1'}}
        with self.assertRaisesRegex(telegram.Refused, 'invalid GitHub approval key'):
            self.bridge.apply_github_approval({}, q, fields)

    def test_receipt_reference_supplies_ledger_timestamp(self):
        fields = telegram.github_approval_question(self.question())
        q = {'key': 'ghask-7-'+'a'*12+'-attempt-1', 'pending': {'answer': 'اعتمد'},
             'receipt': {'reference': 'ledger:bad'}}
        with self.assertRaisesRegex(telegram.Refused, 'invalid GitHub approval receipt reference'):
            self.bridge.apply_github_approval({}, q, fields)

    def test_owner_refusal_writes_no_marker(self):
        q = {'question': self.question(), 'pending': {'answer': 'لا'}}
        self.assertEqual(telegram.result_message(dict(q, application='refused')),
                         'PR #7 — تم استلام الرفض؛ لم يُطبّق أي تغيير.')
        self.assertFalse((self.state/'owner-approved-github-7').exists())


if __name__ == '__main__':
    unittest.main()
