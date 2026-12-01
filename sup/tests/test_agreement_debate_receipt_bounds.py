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
        def verify_stub(ev, snapshots=None):
            agent = 'codex' if ev.parent == self.round/'codex' else 'claude'
            metadata, _ = pa.document(self.round/agent/(agent+'-position.md'))
            if snapshots is not None:
                snapshots['config.json'] = json.loads((ev / 'config.json').read_text())
                snapshots['answer.sha256'] = (ev / 'answer.sha256').read_bytes()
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


class OwnerManifestBounds(unittest.TestCase):
    def setUp(self):
        self.h = producer_fixture.ProducerTests('test_debate_five_rounds_queue_owner_question_once')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.debate_launcher(converge=99)
        self.out = self.h.produce()
        self.root = Path(self.out['directory'])
        self.manifest = self.root/'owner-candidates.json'

    def scope(self):
        audit = json.loads((self.root/'debate.json').read_text())
        return ap.debate.AuthorityContext(audit['slice'], self.h.p.base, self.h.p.owner).scope()

    def test_owner_manifest_limit_plus_one_refuses_before_decode(self):
        self.manifest.write_bytes(b' '* (ap.debate.MAX_RECEIPT_BYTES+1))
        with self.assertRaises(ValueError) as raised:
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        self.assertEqual(str(raised.exception), 'packet agreement: receipt exceeds 1048576 bytes')

    def test_owner_manifest_symlink_refuses_at_leaf_open(self):
        saved = self.manifest.read_bytes()
        self.manifest.unlink()
        self.manifest.symlink_to(self.root/'inputs.md')
        try:
            with self.assertRaises(ValueError) as raised:
                ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
            self.assertEqual(str(raised.exception), 'packet agreement: symlinked receipt')
        finally:
            self.manifest.unlink()
            self.manifest.write_bytes(saved)

    def test_owner_manifest_parse_and_digest_share_one_snapshot(self):
        from agreement_debate import proposal
        bodies = ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        owner = self.h.selection_owner(self.root, answer='B')
        selection = ap.debate.selection(owner, 'S1', self.root)
        audit = json.loads((self.root/'debate.json').read_text())
        audit['resolution'] = 'owner'
        audit['owner_selection'] = selection
        (self.root/'debate.json').write_text(json.dumps(audit))
        scope = self.scope()
        chosen = bodies[{'A': 'Codex', 'B': 'Claude'}[selection['choice']]]
        final = proposal(audit['slice'], scope, chosen, self.h.p.base,
                         pa.document(self.root/'inputs.md')[0], legacy=audit.get('protocol') is None)
        original = self.manifest.read_bytes()
        captured_digest = []
        capture = ap.debate.capture_receipt
        changed = False
        def swap_after_capture(path):
            nonlocal changed
            raw = capture(path)
            if Path(path) == self.manifest and not changed:
                captured_digest.append(hashlib.sha256(raw).hexdigest())
                changed_manifest = dict(json.loads(raw), slice_id='S2')
                self.manifest.write_bytes(json.dumps(changed_manifest).encode())
                changed = True
            return raw
        try:
            with unittest.mock.patch.object(ap.debate, 'capture_receipt', side_effect=swap_after_capture):
                selected = ap.debate.verify_audit(self.root, 'S1', self.h.p.base, scope, final, owner)
            self.assertEqual(selected, selection)
            self.assertEqual(selected['packet_sha256'], pa.sha(self.root/'owner-B.md'))
            self.assertEqual(captured_digest, [hashlib.sha256(original).hexdigest()])
        finally:
            self.manifest.write_bytes(original)

    def test_changed_manifest_keeps_exact_selection_refusal(self):
        owner = self.h.selection_owner(self.root, answer='B')
        manifest = json.loads(self.manifest.read_text())
        self.manifest.write_text(json.dumps(manifest, indent=1))
        with self.assertRaises(ValueError) as raised:
            ap.debate.selection(owner, 'S1', self.root)
        self.assertEqual(str(raised.exception), 'owner packet selection does not bind these candidate hashes')
        self.manifest.write_text(json.dumps(manifest))
        packet = self.root/'owner-A.md'
        packet.write_bytes(packet.read_bytes()+b' ')
        with self.assertRaises(ValueError) as raised:
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, owner)
        self.assertEqual(str(raised.exception), 'packet agreement: owner candidate manifest changed')

    def test_missing_unreadable_and_nonobject_manifest_refuse_exactly(self):
        saved = self.manifest.read_bytes()
        self.manifest.unlink()
        with self.assertRaises(ValueError) as raised:
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        self.assertEqual(str(raised.exception), 'packet agreement: missing receipt')
        self.manifest.write_bytes(saved)
        real_open = os.open
        manifest_opens = []
        def deny_manifest_only(path, *args, **kwargs):
            if Path(path) == self.manifest:
                manifest_opens.append(path)
                raise OSError(errno.EACCES, 'denied')
            return real_open(path, *args, **kwargs)
        with unittest.mock.patch.object(ap.debate.os, 'open', side_effect=deny_manifest_only):
            with self.assertRaises(ValueError) as raised:
                ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        self.assertEqual(len(manifest_opens), 1)
        self.assertEqual(str(raised.exception), 'packet agreement: receipt could not be read safely')
        self.manifest.write_bytes(b'[]')
        with self.assertRaises(ValueError) as raised:
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        self.assertEqual(str(raised.exception), 'packet agreement: malformed receipt')
        self.manifest.write_bytes(saved)

    def test_owner_manifest_decodes_strict_utf8(self):
        saved = self.manifest.read_bytes()
        template = json.dumps(dict(json.loads(saved), slice_id='SPLACEHOLDER')).encode()
        invalid = template.replace(b'PLACEHOLDER', b'\xff')
        valid = template.replace(b'PLACEHOLDER', 'é'.encode())
        self.assertEqual(ap.debate.parse_receipt(valid)['slice_id'], 'Sé')
        self.manifest.write_bytes(invalid)
        try:
            with self.assertRaises(ValueError) as raised:
                ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
            self.assertEqual(str(raised.exception), 'packet agreement: malformed receipt')
            self.manifest.write_bytes(saved)
            ap.debate.verify_audit(self.root, 'S1', self.h.p.base, self.scope(), None, self.h.p.owner)
        finally:
            self.manifest.write_bytes(saved)


if __name__ == '__main__':
    unittest.main()
