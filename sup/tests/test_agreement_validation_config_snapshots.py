"""Position checks consume the exact verifier-checked evidence snapshots."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from sup.tests import test_agreement_producer as producer_fixture
import agreement_producer as ap
import packet_agreement as pa
from isolation_policy import digest


class PositionSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.h = producer_fixture.ProducerTests('test_debate_round_two_agrees')
        self.h.setUp()
        self.addCleanup(self.h.doCleanups)
        self.h.debate_launcher(converge=2)
        self.root = Path(self.h.produce()['directory'])
        self.round = self.root / 'round-2'
        self.paths = [
            self.round / agent.lower() / (agent.lower() + '-isolation') / name
            for agent in ('Codex', 'Claude')
            for name in ('config.json', 'answer.sha256')
        ]

    def check(self):
        return ap.position_checks(self.round, self.h.p.base, 2, reject=False)

    def swap_after_verify(self, selected, replacement, override_snapshot=False):
        actual = ap.verify
        changed = []

        def verify_then_swap(ev, snapshots=None):
            receipt = actual(ev, snapshots=snapshots)
            path = ev / selected
            if override_snapshot:
                snapshots[selected] = replacement
            else:
                path.write_bytes(replacement)
            changed.append(path)
            return receipt

        return verify_then_swap, changed

    def assert_not_reopened(self, changed):
        read_text = Path.read_text
        read_bytes = Path.read_bytes

        def checked_read_text(path, *args, **kwargs):
            if path in changed:
                self.fail('post-verification evidence path was reopened')
            return read_text(path, *args, **kwargs)

        def checked_read_bytes(path, *args, **kwargs):
            if path in changed:
                self.fail('post-verification evidence path was reopened')
            return read_bytes(path, *args, **kwargs)

        with patch.object(Path, 'read_text', checked_read_text), patch.object(
            Path, 'read_bytes', checked_read_bytes
        ):
            bodies = self.check()
        self.assertEqual(set(bodies), {'Codex', 'Claude'})

    def test_verified_config_snapshot_survives_post_verify_path_swap(self):
        verify, changed = self.swap_after_verify('config.json', b'{}')
        with patch.object(ap, 'verify', side_effect=verify):
            try:
                self.assert_not_reopened(changed)
            except ValueError as error:
                self.assertEqual(str(error), 'packet agreement: position inputs/base differs')
                raise

    def test_verified_answer_digest_snapshot_survives_post_verify_path_swap(self):
        verify, changed = self.swap_after_verify('answer.sha256', b'0' * 64)
        with patch.object(ap, 'verify', side_effect=verify):
            try:
                self.assert_not_reopened(changed)
            except ValueError as error:
                self.assertEqual(str(error), 'packet agreement: position output/time differs')
                raise

    def test_position_checks_without_swap_pass(self):
        self.assertEqual(set(self.check()), {'Codex', 'Claude'})

    def test_verify_stub_without_snapshots_refuses_through_keyerror_path(self):
        with patch.object(ap, 'verify', return_value={'run_id': 'unused'}):
            with self.assertRaises(KeyError):
                self.check()

    def test_verify_digest_failures_do_not_publish_snapshots(self):
        config_path, answer_path = self.paths[0].parent / 'config.json', self.paths[1]
        for path, replacement, message, expected_snapshots in (
            (config_path, b'{}', 'sandbox configuration hash differs', set()),
            (answer_path, b'0' * 64, 'access log missing, truncated or modified: answer.sha256', {'config.json'}),
        ):
            original = path.read_bytes()
            snapshots = {}
            try:
                path.write_bytes(replacement)
                with self.assertRaises(ValueError) as caught:
                    ap.verify(path.parent, snapshots=snapshots)
                self.assertEqual(str(caught.exception), message)
                self.assertEqual(set(snapshots), expected_snapshots)
            finally:
                path.write_bytes(original)

    def test_invalid_config_is_not_published_as_verified_snapshot(self):
        evidence = self.paths[0].parent
        config_path = evidence / 'config.json'
        receipt_path = evidence / 'receipt.json'
        config_bytes, receipt_bytes = config_path.read_bytes(), receipt_path.read_bytes()
        snapshots = {}
        try:
            config = json.loads(config_bytes)
            config['cwd'] = []
            config_path.write_text(json.dumps(config))
            receipt = json.loads(receipt_bytes)
            receipt['config_hash'] = digest(config)
            receipt_path.write_text(json.dumps(receipt))
            with self.assertRaises(ValueError):
                ap.verify(evidence, snapshots=snapshots)
            self.assertNotIn('config.json', snapshots)
        finally:
            config_path.write_bytes(config_bytes)
            receipt_path.write_bytes(receipt_bytes)

    def test_answer_digest_snapshot_uses_strict_decode_and_strip(self):
        verify, _ = self.swap_after_verify('answer.sha256', b'\xff', True)
        with patch.object(ap, 'verify', side_effect=verify):
            with self.assertRaises(UnicodeDecodeError):
                self.check()
        actual = ap.verify

        def padded_snapshot(ev, snapshots=None):
            receipt = actual(ev, snapshots=snapshots)
            snapshots['answer.sha256'] = b'  ' + snapshots['answer.sha256'].strip() + b' \n'
            return receipt

        with patch.object(ap, 'verify', side_effect=padded_snapshot):
            self.assertEqual(set(self.check()), {'Codex', 'Claude'})

    def test_default_verify_still_returns_receipt_dict(self):
        receipt = ap.verify(self.paths[0].parent)
        self.assertIsInstance(receipt, dict)
        self.assertIn('run_id', receipt)

    def test_position_extraction_history_preserves_previous_behavior(self):
        certificate = json.loads(
            (SUP / 'agreement_producer_parts/extraction.json').read_text()
        )
        position = next(row for row in certificate['functions'] if row['name'] == 'position_checks')
        self.assertEqual(position['behavior_history'], [{
            'body_sha256': '2da4eeaae5d21388a72a6ef4177acfb83a0a1415bc96f70d695e78dd8e4dfb1d',
            'reason': (
                'A1-04 precursor only: typed scoped-analysis under the unchanged position physical policy; '
                'mandatory full isolation proof and purpose-separated packet consumers; no scope producer activation. '
                'B15-127-v3: nested revision receipts are captured once with bounded no-follow reads; their '
                'captured bytes supply both launcher digest and revision decisions.'
            ),
        }])


if __name__ == '__main__':
    unittest.main()
