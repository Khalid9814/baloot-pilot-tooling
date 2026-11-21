"""Bounded, single-capture receipt checks on real producer fixtures."""
import errno
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import unittest.mock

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

    def test_audit_comparisons_use_one_captured_receipt_snapshot(self):
        for rel in ('revision.json', 'codex/revision.json', 'status.json'):
            with self.subTest(snapshot_reopen=rel):
                path = self.round/rel
                original = path.read_bytes()
                captured = ap.debate.capture_receipt
                changed = False
                def swap_after_capture(receipt):
                    nonlocal changed
                    raw = captured(receipt)
                    if Path(receipt) == path and not changed:
                        path.write_text('{}')
                        changed = True
                    return raw
                try:
                    with unittest.mock.patch.object(ap.debate, 'capture_receipt', side_effect=swap_after_capture):
                        ap.debate.verify_audit(self.root, 'S1', self.h.p.base,
                            self.scope(), None, self.h.p.owner)
                    self.assertTrue(changed)
                finally:
                    path.write_bytes(original)

    def test_capture_non_missing_oserror_refuses_safely(self):
        error = OSError(errno.ENOTDIR, 'not a directory')
        with unittest.mock.patch.object(ap.debate.os, 'open', side_effect=error):
            with self.assertRaisesRegex(ValueError, 'packet agreement: receipt could not be read safely'):
                ap.debate.capture_receipt(self.round/'status.json')

    def test_position_checks_wraps_bad_nested_receipt_shapes(self):
        path = self.round/'codex/revision.json'; saved = path.read_bytes()
        config_path = self.round/'codex/codex-isolation/config.json'
        config = json.loads(config_path.read_text())
        old_hash = config['position']['revision_sha256']
        def verify_stub(ev):
            agent = 'codex' if ev.parent == self.round/'codex' else 'claude'
            metadata, _ = pa.document(self.round/agent/(agent+'-position.md'))
            return {'run_id': metadata['run_id']}
        for raw, parser_side_effect in ((b'[]', None), (b'['*20000, RecursionError)):
            with self.subTest(receipt_size=len(raw)):
                path.write_bytes(raw)
                config['position']['revision_sha256'] = hashlib.sha256(raw).hexdigest()
                config_path.write_text(json.dumps(config))
                try:
                    with unittest.mock.patch.object(ap, 'verify', side_effect=verify_stub):
                        if parser_side_effect is None:
                            with self.assertRaisesRegex(ValueError, 'packet agreement: malformed receipt'):
                                self.check_position()
                        else:
                            with unittest.mock.patch.object(ap.debate, 'parse_receipt', side_effect=parser_side_effect):
                                with self.assertRaisesRegex(ValueError, 'packet agreement: malformed receipt'):
                                    self.check_position()
                finally:
                    path.write_bytes(saved)
                    config['position']['revision_sha256'] = old_hash
                    config_path.write_text(json.dumps(config))

    def test_malformed_and_nonobject_receipts_refuse_cleanly(self):
        for raw in (b'{', b'[]', b'\xff', b'['*20000):
            with self.subTest(raw=raw[:8]), self.assertRaisesRegex(ValueError, 'packet agreement: malformed receipt'):
                ap.debate.parse_receipt(raw)


if __name__ == '__main__':
    unittest.main()
