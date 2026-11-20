import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / 'merge_slot.py'
HEAD = 'a' * 40


class MergeBlockerStoreValidation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.path = self.state / 'merge-blockers.json'

    def invoke(self, *args, timeout=None):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        return subprocess.run([sys.executable, '-B', str(CLI), *args, '--state', str(self.state)],
                              cwd=CLI.parents[2], env=env, text=True, capture_output=True, timeout=timeout)

    def blocker(self, stage='order', pr=7, head=HEAD):
        return self.invoke('blocker', '--stage', stage, '--pr', str(pr), '--head', head,
                           '--reason', 'owner-readiness-wait', '--dependency', 'approval', '--status', 'retry')

    def row(self, stage, **extra):
        row = dict(stage=stage, pr=7, head=HEAD, reason_code='held', dependency='owner',
                   status='inhibited', first_seen=10, last_seen=20)
        row.update(extra)
        return row

    def test_duplicate_keys_refuse_without_replacing_any_stage(self):
        original = b'{"order":[],"order":[],"other":[]}'
        self.path.write_bytes(original)
        result = self.blocker()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('merge-slot refused:', result.stderr)
        self.assertEqual(self.path.read_bytes(), original)

    def test_malformed_unrelated_stage_refuses_full_store_replacement(self):
        original = json.dumps({'order': [], 'other': [dict(self.row('other'), unknown=True)]}).encode()
        self.path.write_bytes(original)
        result = self.blocker()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.path.read_bytes(), original)

    def test_symlink_and_dangling_symlink_are_not_followed(self):
        target = self.state / 'target'
        target.write_bytes(b'{"order":[],"other":[]}')
        self.path.symlink_to(target)
        result = self.blocker()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(target.read_bytes(), b'{"order":[],"other":[]}')
        self.path.unlink()
        self.path.symlink_to(self.state / 'missing')
        result = self.blocker()
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue(self.path.is_symlink())

    def test_nonregular_path_is_refused(self):
        self.path.mkdir()
        self.assertNotEqual(self.blocker().returncode, 0)
        self.assertTrue(self.path.is_dir())

    def test_fifo_is_refused_without_blocking(self):
        os.mkfifo(self.path)
        try:
            result = self.invoke('blocker', '--stage', 'order', '--pr', '7', '--head', HEAD,
                                 '--reason', 'owner-readiness-wait', '--dependency', 'approval',
                                 '--status', 'retry', timeout=3)
        except subprocess.TimeoutExpired:
            self.fail('merge-slot blocked while opening FIFO merge-blockers store')
        self.assertEqual(result.returncode, 1)
        self.assertIn('merge-slot refused: merge-blockers store is not a regular file', result.stderr)
        self.assertTrue(self.path.is_fifo())

    def test_invalid_head_refuses_write_without_changing_bytes_then_valid_write_works(self):
        original = b'{"order":[],"other":[]}'
        self.path.write_bytes(original)
        result = self.invoke('blocker', '--stage', 'order', '--pr', '7', '--head', 'XYZ',
                             '--reason', 'held', '--dependency', 'owner', '--status', 'retry')
        self.assertEqual(result.returncode, 1)
        self.assertIn('merge-slot refused: invalid merge-blockers head', result.stderr)
        self.assertEqual(self.path.read_bytes(), original)
        valid = self.blocker()
        self.assertEqual(valid.returncode, 0, valid.stderr)

    def test_missing_reason_refuses_write_without_changing_bytes_then_valid_write_works(self):
        original = b'{"order":[],"other":[]}'
        self.path.write_bytes(original)
        result = self.invoke('blocker', '--stage', 'order', '--pr', '7', '--head', HEAD,
                             '--dependency', 'owner', '--status', 'retry')
        self.assertEqual(result.returncode, 1)
        self.assertIn('merge-slot refused: invalid merge-blockers reason_code', result.stderr)
        self.assertEqual(self.path.read_bytes(), original)
        valid = self.blocker()
        self.assertEqual(valid.returncode, 0, valid.stderr)

    def test_order_fallback_refusal_keeps_invalid_bytes_and_reports_error(self):
        original = b'{"order":[],"order":[],"unrelated":[]}'
        self.path.write_bytes(original)
        result = self.invoke('order', '--repo', str(self.state / 'missing-repo'))
        self.assertEqual(result.returncode, 1)
        self.assertIn('merge-slot refused:', result.stderr)
        self.assertEqual(self.path.read_bytes(), original)

    def test_valid_update_preserves_other_stage_and_first_seen(self):
        existing = {'order': [self.row('order', reason_code='owner-readiness-wait',
                                       dependency='approval', status='retry', first_seen=11, detail='old')],
                    'other': [self.row('other')], 'empty': []}
        self.path.write_text(json.dumps(existing))
        result = self.blocker(pr=7, head=HEAD)
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(self.path.read_text())
        self.assertEqual(saved['other'], existing['other'])
        self.assertEqual(saved['empty'], [])
        self.assertEqual(saved['order'][0]['first_seen'], 11)
        self.assertGreaterEqual(saved['order'][0]['last_seen'], 11)

    def test_schema_accepts_null_pr_empty_head_and_empty_stage(self):
        valid = {'order': [dict(self.row('order'), pr=None, head='')], 'empty': []}
        self.path.write_text(json.dumps(valid))
        result = self.blocker()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.path.read_text())['empty'], [])


if __name__ == '__main__':
    unittest.main()
