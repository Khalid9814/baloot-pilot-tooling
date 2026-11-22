"""Scope-gap delivery preserves exact paths and binds the central incident."""
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sup.prep import scope_delivery
import owner_telegram


class ScopeDelivery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        self.paths = ['dir/a file;$(touch nope).py', 'src/b.py']
        self.incident = ('7 SCOPE_UPDATE_REQUIRED ' + '\n'.join(self.paths) + '\n').encode()
        (self.state/'ESCALATE-7').write_bytes(self.incident)

    def run_delivery(self, paths=None, receipt_status='sent'):
        paths = paths or self.paths
        payload = base64.b64encode('\n'.join(paths).encode()).decode()
        expected = json.dumps(sorted(paths), ensure_ascii=True)
        key = 'SCOPE-UPDATE pr=#7 paths=' + hashlib.sha256(expected.encode()).hexdigest()
        question = f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #7: {expected}?'
        qid = hashlib.sha256(key.encode()).hexdigest()
        (self.state/'owner-telegram-state.json').write_text(json.dumps({'questions': {qid: dict(
            key=key, question=question, status=receipt_status, message_id=10,
            scope_incident_sha256=hashlib.sha256(self.incident).hexdigest())}}))
        receipt = dict(question_id=qid, message_id=10)
        with patch.object(scope_delivery.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 0, 'stdout': json.dumps(receipt).encode()})()) as ask:
            result = scope_delivery.deliver(self.state, '7', payload, ['fake-owner-ask'])
        return result, ask, key, expected

    def test_scope_gap_uses_central_owner_ask(self):
        receipt, ask, key, question = self.run_delivery()
        self.assertEqual(ask.call_args.args[0], ['fake-owner-ask'])
        self.assertEqual(receipt['question_id'], hashlib.sha256(key.encode()).hexdigest())
        self.assertTrue(owner_telegram.pr_scope(json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]['question']))

    def test_lifecycle_dispatch_transports_literal_paths_on_stdin(self):
        claims = Path(__file__).resolve().parents[1] / 'prep/claims.sh'
        capture = self.state/'payload'
        paths = 'dir/a file;$(touch nope).py\nsrc/b.py'
        script = (f"source {str(claims)!r}; D={str(Path(__file__).resolve().parents[2])!r}; "
                  f"S={str(self.state)!r}; python3() {{ cat > {str(capture)!r}; }}; "
                  'lifecycle ask-scope 7 "$SCOPE_PATHS"')
        result = subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                                env=dict(os.environ, BALOOT_HOST='khalidWorks', SCOPE_PATHS=paths), check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(base64.b64decode(capture.read_bytes(), validate=True).decode(), paths)

    def test_scope_incident_digest_is_exact_written_bytes(self):
        receipt, _, _, _ = self.run_delivery()
        record=json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]
        self.assertEqual(record['scope_incident_sha256'], hashlib.sha256(self.incident).hexdigest())

    def test_paths_are_canonical_and_key_is_bound_to_exact_sorted_array(self):
        receipt, _, key, expected = self.run_delivery()
        record=json.loads((self.state/'owner-telegram-state.json').read_text())['questions'][receipt['question_id']]
        self.assertEqual(record['question'], f'Add to EXPECTED_FILES for Khalid9814/baloot-platform #7: {expected}?')
        self.assertEqual(key.rsplit('=', 1)[1], hashlib.sha256(expected.encode()).hexdigest())
        self.assertEqual(owner_telegram.pr_scope(record['question'])['paths'], sorted(self.paths))

    def test_refusal_and_missing_receipt_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'refused'):
            self.run_delivery(receipt_status='refused')
        with patch.object(scope_delivery.subprocess, 'run', return_value=type('Result', (), {
                'returncode': 1, 'stdout': b''})()):
            with self.assertRaisesRegex(ValueError, 'refused'):
                scope_delivery.deliver(self.state, '7', base64.b64encode('\n'.join(self.paths).encode()).decode())

    def test_changed_paths_and_invalid_pr_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_delivery(['different.py'])
        with self.assertRaisesRegex(ValueError, 'invalid PR'):
            scope_delivery.deliver(self.state, '0', base64.b64encode(b'a.py').decode(), ['unused'])

    def test_no_scope_gap_makes_no_owner_call(self):
        (self.state/'ESCALATE-7').unlink()
        with patch.object(scope_delivery.subprocess, 'run') as ask:
            with self.assertRaisesRegex(ValueError, 'missing'):
                scope_delivery.deliver(self.state, '7', base64.b64encode(b'a.py').decode())
        ask.assert_not_called()


if __name__ == '__main__':
    unittest.main()
