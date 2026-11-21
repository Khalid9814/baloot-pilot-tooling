"""Bound and validate pending owner journals before recovery."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from sup.tests import owner_fixture

SUP = Path(__file__).resolve().parents[1]
LIMIT = 256 * 1024


class OwnerRecordRecoveryBounds(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.paths = owner_fixture.write(self.root)
        self.journal = self.root / 'ledger.owner-record.pending.json'
        self.env = dict(os.environ, **self.paths, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0',
                        PYTHONDONTWRITEBYTECODE='1')

    def cli(self, timeout=10, question='Authorize next?', answer='yes'):
        return subprocess.run([sys.executable, str(SUP / 'owner_record.py'), 'NEXT', question, answer],
                              env=self.env, capture_output=True, text=True, timeout=timeout)

    def assert_refused_unchanged(self, expected):
        ledger = Path(self.paths['LEDGER'])
        chain = Path(self.paths['OWNER_CHAIN'])
        before = ledger.read_bytes(), chain.read_bytes()
        result = self.cli(timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(expected, result.stderr)
        self.assertEqual((ledger.read_bytes(), chain.read_bytes()), before)
        self.assertTrue(self.journal.exists())

    def pending(self, question='Authorize next?', answer='yes'):
        ledger_path = Path(self.paths['LEDGER'])
        chain_path = Path(self.paths['OWNER_CHAIN'])
        old = ledger_path.read_text()
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        from plan_owner import CHAIN
        head = CHAIN.verify(chain_path.read_text(), CHAIN.inventory(old, plan))
        stamp = '2026-11-20T00:00:00Z'
        block = f'- {stamp} OWNER chat NEXT Question: «{question}» Answer verbatim: «{answer}»'
        addition = block + '\n'
        return dict(before_length=len(old), before_sha256=CHAIN.digest(old),
                    after_sha256=CHAIN.digest(old + addition), addition=addition,
                    line=old.count('\n') + 1, stamp=stamp, head=head, block=block)

    def test_limit_plus_one_refuses_without_appending(self):
        raw = json.dumps(self.pending(), separators=(',', ':')).encode()
        self.assertLess(len(raw), LIMIT)
        self.journal.write_bytes(raw + b' ' * (LIMIT + 1 - len(raw)))
        self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')

    def test_exact_limit_valid_intent_recovers(self):
        raw = json.dumps(self.pending(), separators=(',', ':')).encode()
        self.assertLess(len(raw), LIMIT)
        self.journal.write_bytes(raw + b' ' * (LIMIT - len(raw)))
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.journal.exists())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(),
                     CHAIN.inventory(Path(self.paths['LEDGER']).read_text(), plan))

    def test_symlink_to_valid_intent_refuses_before_recovery(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.journal.write_bytes(json.dumps(self.pending()).encode())
        target = self.root / 'valid-intent.json'
        self.journal.replace(target)
        self.journal.symlink_to(target)
        self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')

    def test_fifo_journal_refuses_without_blocking(self):
        os.mkfifo(self.journal)
        held = os.open(self.journal, os.O_RDWR | os.O_NONBLOCK)
        try:
            os.write(held, b'{}')
            self.assert_refused_unchanged('regular bounded repair record required: ledger.owner-record.pending.json')
        finally:
            os.close(held)

    def test_malformed_journal_refuses_without_appending(self):
        self.journal.write_bytes(b'{')
        self.assert_refused_unchanged('owner pending journal malformed JSON')

    def test_deeply_nested_journal_refuses_without_appending(self):
        self.journal.write_bytes(b'{"a":' * 10000 + b'0' + b'}' * 10000)
        self.assert_refused_unchanged('owner pending journal malformed JSON')

    def test_non_object_journal_refuses_before_recovery(self):
        self.journal.write_bytes(b'[]')
        self.assert_refused_unchanged('owner pending journal must be an object')

    def test_missing_journal_appends_and_verifies_chained_record(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'OWNER chat NEXT', Path(self.paths['LEDGER']).read_bytes())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(),
                     CHAIN.inventory(Path(self.paths['LEDGER']).read_text(), plan))
        self.assertFalse(self.journal.exists())

    def test_oversized_new_record_refuses_before_persisting_or_appending(self):
        ledger = Path(self.paths['LEDGER'])
        chain = Path(self.paths['OWNER_CHAIN'])
        before = ledger.read_bytes(), chain.read_bytes()
        result = self.cli(timeout=10, question='q' * 70000, answer='a' * 70000)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('owner record too large to journal recoverably', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual((ledger.read_bytes(), chain.read_bytes()), before)
        self.assertFalse(self.journal.exists())

    def test_new_record_at_journal_cap_succeeds(self):
        question = 'q' * 65000
        answer = 'a' * 65000
        raw_pending = json.dumps(self.pending(question, answer), ensure_ascii=False).encode()
        self.assertLessEqual(len(raw_pending), LIMIT)
        self.assertLessEqual(LIMIT - len(raw_pending), 4096)
        result = self.cli(timeout=10, question=question, answer=answer)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.journal.exists())
        from plan_owner import CHAIN
        plan = json.loads(Path(self.paths['OWNER_CHAIN_PLAN']).read_text())
        ledger = Path(self.paths['LEDGER']).read_text()
        self.assertIn(f'Question: «{question}» Answer verbatim: «{answer}»', ledger)
        CHAIN.verify(Path(self.paths['OWNER_CHAIN']).read_text(), CHAIN.inventory(ledger, plan))


if __name__ == '__main__':
    unittest.main()
