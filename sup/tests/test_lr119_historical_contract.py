"""Pin the historical LR119 contract using a synthetic Telegram archive."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
ROOT = SUP.parent
sys.path.insert(0, str(SUP))

from agreement_inputs import answered_inputs, question_key
from owner_channel import callback_answers, require
from owner_telegram_parts.correction import target
from plan_owner import Owner
from sup.tests.owner_fixture import write


class HistoricalLR119Contract(unittest.TestCase):
    DIGEST = '7daf93e1c50c50c9bded505ad71dae0c2bc70a14852223ed002111f7a1fa1914'
    SENDER = 123

    @classmethod
    def setUpClass(cls):
        fixture = json.loads((SUP / 'tests/fixtures/input-refresh/LR119-F0.json').read_text())
        cls.question = fixture['open_questions'][0]

    def test_historical_question_bytes_and_key_are_pinned(self):
        digest = hashlib.sha256(self.question.encode()).hexdigest()
        self.assertEqual(digest, self.DIGEST)
        self.assertEqual(question_key('LR119-F0', self.question),
                         'AGREEMENT-INPUTS LR119-F0 question=' + self.DIGEST)
        self.assertEqual(callback_answers(self.question), {})
        row = self.target_row(self.question)
        self.assertEqual(target(row), False)

    def target_row(self, question, key=None):
        if key is None:
            key = question_key('LR119-F0', question)
        return dict(question=question, key=key, pending=dict(kind='text'))

    def test_correction_target_requires_historical_exclusion_and_matching_key(self):
        ordinary = 'LR119-F0: [missing-primary-source] ordinary question.'
        self.assertEqual(target(self.target_row(ordinary)), True)
        self.assertEqual(target(self.target_row(ordinary, key='wrong-key')), False)

    def make_receipt(self, root, question, answer='اعتمد', update_id=219656006):
        message_id = 20
        callback = {
            'update_id': update_id,
            'callback_query': {
                'id': 'synthetic-callback',
                'from': {'id': self.SENDER},
                'data': 'ot:' + 'a' * 32 + ':a',
                'message': {
                    'message_id': message_id,
                    'chat': {'id': self.SENDER},
                    'text': question,
                },
            },
        }
        archive = json.dumps(callback, ensure_ascii=False, separators=(',', ':')).encode()
        archive_path = root / 'state/owner-telegram'
        archive_path.mkdir(parents=True, exist_ok=True)
        archive_file = archive_path / f'{update_id}.json'
        archive_file.write_bytes(archive)
        archive_file.chmod(0o600)
        digest = hashlib.sha256(archive).hexdigest()
        qhash = hashlib.sha256(question.encode()).hexdigest()
        block = (
            '- 2026-11-12T01:02:03Z OWNER chat ' + question_key('LR119-F0', question) +
            f' TELEGRAM update_id={update_id} message_id={message_id} from={self.SENDER}' +
            f' raw_sha256={digest} question_sha256={qhash} Question: «{question}»' +
            f' Answer verbatim: «{answer}»'
        )
        return block

    def prepare(self, root, extra=''):
        paths = write(root, extra)
        state = root / 'state'
        owner = Owner(json.loads((root / 'plan.json').read_text()),
                      (root / 'ledger').read_text, (root / 'chain.tsv').read_text,
                      state=state)
        return paths, state, owner

    def test_historical_callback_replay_refuses_answer_mismatch(self):
        for question, should_pass in ((self.question, False), ('Approve S1 scope?', True)):
            with self.subTest(question=question):
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    block = self.make_receipt(root, question)
                    paths, state, _ = self.prepare(root, block)
                    from plan_owner import CHAIN
                    rows = CHAIN.decode(Path(paths['OWNER_CHAIN']).read_text())
                    if should_pass:
                        require(json.loads(rows[-1][4]), rows, state=state)
                    else:
                        with self.assertRaisesRegex(
                                ValueError, '^Telegram archived answer mismatch$'):
                            require(json.loads(rows[-1][4]), rows, state=state)

    def test_historical_receipt_stays_open_and_unused_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            block = self.make_receipt(root, self.question)
            _, state, owner = self.prepare(root, block)
            manifest = dict(open_questions=[self.question], owner_instructions=[])
            first = answered_inputs('LR119-F0', manifest, owner)
            restarted = Owner(json.loads((root / 'plan.json').read_text()),
                              (root / 'ledger').read_text, (root / 'chain.tsv').read_text,
                              state=state)
            second = answered_inputs('LR119-F0', manifest, restarted)
            expected = dict(open_questions=[self.question], owner_instructions=[])
            self.assertEqual(first, expected)
            self.assertEqual(second, expected)

    def test_remedy_replay_ignores_historical_answer_for_same_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            callback = self.make_receipt(root, self.question)
            update_id = 219656007
            reply_id = 21
            typed_archive = {
                'update_id': update_id,
                'message': {
                    'message_id': reply_id,
                    'from': {'id': self.SENDER},
                    'chat': {'id': self.SENDER},
                    'text': 'اعتمد',
                    'reply_to_message': {
                        'message_id': 20,
                        'chat': {'id': self.SENDER},
                        'text': self.question,
                    },
                },
            }
            archive = json.dumps(typed_archive, ensure_ascii=False,
                                 separators=(',', ':')).encode()
            archive_file = root / 'state/owner-telegram' / f'{update_id}.json'
            archive_file.write_bytes(archive)
            archive_file.chmod(0o600)
            typed = ('- 2026-11-13T01:02:03Z OWNER chat ' +
                     question_key('LR119-F0', self.question) +
                     f' TELEGRAM update_id={update_id} message_id=20 from={self.SENDER}' +
                     f' raw_sha256={hashlib.sha256(archive).hexdigest()}' +
                     f' question_sha256={self.DIGEST} Question: «{self.question}»' +
                     ' Answer verbatim: «اعتمد»')
            _, state, owner = self.prepare(root, callback + '\n' + typed)
            manifest = dict(open_questions=[self.question], owner_instructions=[])
            result = answered_inputs('LR119-F0', manifest, owner)
            self.assertEqual(result, manifest)


if __name__ == '__main__':
    unittest.main()
