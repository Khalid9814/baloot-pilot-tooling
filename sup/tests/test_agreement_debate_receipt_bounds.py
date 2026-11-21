"""Bounded, single-capture receipt checks on real producer fixtures."""
import errno
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import test_agreement_producer as producer_fixture
import agreement_producer as ap
import packet_agreement as pa


class ReceiptBounds(unittest.TestCase):
    def setUp(self):
        self.h = producer_fixture.ProducerTests('test_debate_round_two_agrees')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.debate_launcher(converge=2)
        self.out = self.h.produce()
        self.root = Path(self.out['directory'])
        self.round = self.root/'round-2'

    def check_position(self, agent='codex'):
        return ap.position_checks(self.round, self.h.p.base, 2, reject=False)

    def scope(self):
        audit = json.loads((self.root/'debate.json').read_text())
        return ap.debate.AuthorityContext(audit['slice'], self.h.p.base, self.h.p.owner).scope()

    def test_position_revision_bound_refuses(self):
        path = self.round/'codex/revision.json'
        path.write_bytes(b' ' * (ap.debate.MAX_RECEIPT_BYTES + 1))
        with self.assertRaisesRegex(ValueError, r'packet agreement: receipt exceeds 1048576 bytes'):
            self.check_position()

    def test_position_revision_nofollow_refuses(self):
        path = self.round/'codex/revision.json'; saved = path.read_bytes(); path.unlink()
        path.symlink_to(self.round/'revision.json')
        try:
            with self.assertRaisesRegex(ValueError, 'packet agreement: symlinked receipt'):
                self.check_position()
        finally:
            path.unlink(); path.write_bytes(saved)

    def test_position_revision_uses_captured_bytes(self):
        path = self.round/'codex/revision.json'
        capture = ap.debate.capture_receipt
        def swapped(receipt):
            raw = capture(receipt)
            if Path(receipt) == path:
                path.write_text('{}')
            return raw
        with unittest.mock.patch.object(ap.debate, 'capture_receipt', side_effect=swapped):
            self.check_position()

    def test_round_revision_limit_plus_one_refuses_before_decode(self):
        (self.round/'revision.json').write_bytes(b' '* (ap.debate.MAX_RECEIPT_BYTES+1))
        with self.assertRaisesRegex(ValueError, r'packet agreement: receipt exceeds 1048576 bytes'):
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base,
                self.scope(), None, self.h.p.owner)

    def test_missing_round_revision_refuses(self):
        (self.round/'revision.json').unlink()
        with self.assertRaisesRegex(ValueError, 'packet agreement: missing receipt'):
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base,
                self.scope(), None, self.h.p.owner)

    def test_each_agent_revision_limit_plus_one_refuses_before_decode(self):
        for agent in ('codex', 'claude'):
            with self.subTest(agent=agent):
                path = self.round/f'{agent}/revision.json'; saved = path.read_bytes()
                path.write_bytes(b' '*(ap.debate.MAX_RECEIPT_BYTES+1))
                try:
                    with self.assertRaisesRegex(ValueError, r'packet agreement: receipt exceeds 1048576 bytes'):
                        self.check_position(agent)
                finally:
                    path.write_bytes(saved)

    def test_status_limit_plus_one_refuses_before_decode(self):
        (self.round/'status.json').write_bytes(b' '*(ap.debate.MAX_RECEIPT_BYTES+1))
        with self.assertRaisesRegex(ValueError, r'packet agreement: receipt exceeds 1048576 bytes'):
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base,
                self.scope(), None, self.h.p.owner)

    def test_symlinked_receipts_refuse_at_the_leaf_open(self):
        for rel in ('revision.json', 'codex/revision.json', 'claude/revision.json', 'status.json'):
            with self.subTest(path=rel):
                path = self.round/rel; saved = path.read_bytes(); path.unlink()
                path.symlink_to(self.round/'inputs.md')
                try:
                    with self.assertRaisesRegex(ValueError, 'packet agreement: symlinked receipt'):
                        ap.debate.verify_audit(self.root, 'S1', self.h.p.base,
                            self.scope(), None, self.h.p.owner)
                finally:
                    path.unlink(); path.write_bytes(saved)

    def test_nonregular_receipts_refuse(self):
        for rel in ('revision.json', 'codex/revision.json', 'claude/revision.json', 'status.json'):
            with self.subTest(path=rel):
                path = self.round/rel; saved = path.read_bytes(); path.unlink(); os.mkfifo(path)
                try:
                    with self.assertRaisesRegex(ValueError, 'packet agreement: receipt is not a regular file'):
                        ap.debate.capture_receipt(path)
                finally:
                    path.unlink(); path.write_bytes(saved)

    def test_comparison_uses_the_captured_receipt_bytes(self):
        return self.test_position_revision_uses_captured_bytes()

    def test_malformed_and_nonobject_receipts_refuse_cleanly(self):
        for raw in (b'{', b'[]', b'\xff', b'['*2000+b']'*2000):
            with self.subTest(raw=raw[:8]), self.assertRaisesRegex(ValueError, 'packet agreement: malformed receipt'):
                ap.debate.parse_receipt(raw)


if __name__ == '__main__':
    unittest.main()
