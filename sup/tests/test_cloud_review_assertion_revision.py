"""Original S8 assertions remain pinned beside the explicit staging refusal."""
from pathlib import Path
import tempfile
import unittest
from sup.checks.cloud_follow_revision import historical_test, verify, NAME

ROOT = Path(__file__).resolve().parents[2]


class ExplicitFollowRevision(unittest.TestCase):
    def test_exact_refusal_revision_returns_original_s8_test_bytes(self):
        current = (ROOT/'sup/tests'/NAME).read_bytes()
        old = (ROOT/'sup/cloud_review/history/test_enforce_fix3.before').read_bytes()
        self.assertEqual(historical_test(ROOT,NAME,current),old)
        self.assertNotEqual(current,old)
        self.assertIn(b'self.assertFalse(\'REACHED_CHECK_WAIT\' in result.stdout',current)
        self.assertIn(b'self.assertNotEqual(result.returncode,0,result.stderr)',current)
        self.assertEqual(verify(ROOT),4)

    def test_missing_method_assertion_or_unrelated_edit_cannot_reseal_revision(self):
        current = (ROOT/'sup/tests'/NAME).read_bytes()
        mutations = (
            current.replace(b'def test_live_slot_order_writer_checker_guard_put_and_staging_switch',b'def removed'),
            current.replace(b"self.assertFalse('REACHED_CHECK_WAIT' in result.stdout,result.stderr)",b'pass'),
            current.replace(b'self.assertNotEqual(result.returncode,0,result.stderr)',b'self.assertEqual(result.returncode,0,result.stderr)'),
            current+b'\n# unrelated resealed change\n',
        )
        for raw in mutations:
            with self.subTest(change=raw[-80:]):
                with self.assertRaises(ValueError):
                    historical_test(ROOT,NAME,raw)

    def test_changed_original_bytes_refuse_even_with_matching_current_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            history = root/'sup/cloud_review/history/test_enforce_fix3.before'
            history.parent.mkdir(parents=True)
            history.write_bytes((ROOT/'sup/cloud_review/history/test_enforce_fix3.before').read_bytes()+b'\n')
            with self.assertRaises(ValueError):
                historical_test(root,NAME,(ROOT/'sup/tests'/NAME).read_bytes())

    def test_other_original_inventory_members_are_not_rewritten(self):
        raw = b'class Example: pass\n'
        self.assertEqual(historical_test(ROOT,'test_audit8_b2_cloud.py',raw),raw)

    def test_resealed_follow_inventory_cannot_authorize_a_different_assertion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inventory = root/'sup/cloud_review/follow-tests.json'
            inventory.parent.mkdir(parents=True)
            inventory.write_bytes(b'{}\n')
            with self.assertRaisesRegex(ValueError,'inventory was resealed'):
                verify(root)
