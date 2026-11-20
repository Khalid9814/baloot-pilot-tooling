"""Bounded, no-follow continuation marker and outbox reads."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_continuation as continuation
from pr_lifecycle import save


class RecordBounds(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        (self.state/'fixcount-1726').write_text('10')
        (self.state/'fix-round-limit').write_text('3')
        (self.state/'ESCALATE-1726').write_text('1726 nochange-owner\n')
        save(self.state/'pr-lifecycle-1726.json', dict(
            count=3, epoch=0, stopped=True, grant='', signature='', regate=''))
        self.key, self.question, self.marker = self.request()
        self.outbox = self.state/'owner-telegram-state.json'

    def request(self):
        incident = continuation.incident_digest(self.state, 1726)
        identity = hashlib.sha256(f'10\n3\n{incident}'.encode()).hexdigest()
        key = f'CONTINUE-1726-C10-{identity}'
        question = continuation.question('Khalid9814/baloot-platform', 1726, 10, 3, incident)
        return key, question, self.state/f'owner-continue-ask-1726-{identity}.json'

    def record(self, key=None, question=None, status='requesting'):
        return json.dumps(dict(key=key or self.key, question=question or self.question,
                               status=status)).encode()

    def cli(self, transport):
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT2_SHADOW='0')
        with patch.dict(os.environ, env, clear=True), \
             patch.object(sys, 'argv', ['owner_continuation.py', str(self.state), '1726']), \
             patch('subprocess.run', transport) as send:
            try:
                runpy.run_path(str(SUP/'owner_continuation.py'), run_name='__main__')
                code = 0
            except SystemExit as exc:
                code = exc.code
        return code, send

    def assert_refused(self, path, raw, message=None):
        path.write_bytes(raw)
        code, send = self.cli(subprocess.CompletedProcess([], 0))
        self.assertNotEqual(code, 0)
        send.assert_not_called()
        if message:
            self.assertIn(message, self.stderr)

    def test_marker_exact_limit_accepted_and_one_over_refused(self):
        payload = self.record()
        self.marker.write_bytes(payload + b' '*(4096-len(payload)))
        with patch.dict(os.environ, {'BALOOT_HOST':'khalidWorks','BALOOT2_SHADOW':'0'}), \
             patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as send:
            continuation.ask_stopped(self.state, 1726)
        send.assert_called_once()
        self.marker.write_bytes(payload + b' '*(4097-len(payload)))
        with patch('subprocess.run') as send, self.assertRaisesRegex(ValueError, 'regular bounded repair record required'):
            continuation.ask_stopped(self.state, 1726)
        send.assert_not_called()

    def test_outbox_exact_limit_accepted_and_one_over_refused(self):
        questions = {hashlib.sha256(self.key.encode()).hexdigest():
                     dict(key=self.key, question=self.question, status='sent')}
        payload = json.dumps(dict(questions=questions)).encode()
        self.outbox.write_bytes(payload + b' '*(continuation.CONTINUATION_OUTBOX_MAX_BYTES-len(payload)))
        with patch('subprocess.run') as send: continuation.ask_stopped(self.state, 1726)
        send.assert_not_called()
        self.marker.write_bytes(self.record())
        self.outbox.write_bytes(payload + b' '*(continuation.CONTINUATION_OUTBOX_MAX_BYTES+1-len(payload)))
        with patch('subprocess.run') as send, self.assertRaisesRegex(ValueError, 'regular bounded repair record required'):
            continuation.ask_stopped(self.state, 1726)
        send.assert_not_called()

    def test_marker_and_outbox_symlinks_refuse_before_transport(self):
        target = self.state/'valid.json'; target.write_bytes(self.record())
        for path in (self.marker, self.outbox):
            for dangling in (False, True):
                path.unlink(missing_ok=True)
                path.symlink_to(self.state/'missing.json' if dangling else target)
                with patch.object(sys, 'argv', ['owner_continuation.py', str(self.state), '1726']), \
                     patch.dict(os.environ, {'BALOOT_HOST':'khalidWorks','BALOOT2_SHADOW':'0'}), \
                     patch('subprocess.run') as send, patch('sys.stderr') as stderr, \
                     self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(SUP/'owner_continuation.py'), run_name='__main__')
                self.assertEqual(result.exception.code, 1); send.assert_not_called()
                self.assertIn('[Errno 40]', ''.join(c.args[0] for c in stderr.write.call_args_list))

    def test_nonregular_marker_refuses_with_reader_message(self):
        path = self.state/'owner-continue-ask-1726-bad.json'
        path.mkdir()
        with patch('subprocess.run') as send, self.assertRaisesRegex(
                ValueError, 'regular bounded repair record required: ' + path.name):
            from repair_lifecycle.records import read
            read(path, 4096)
        send.assert_not_called()


if __name__ == '__main__': unittest.main()
