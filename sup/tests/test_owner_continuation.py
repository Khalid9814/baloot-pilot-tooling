"""Offline canonical continuation requests; subprocess delivery is always injected."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import owner_continuation as continuation
from pr_lifecycle import save


class Requests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.state = Path(temp.name)
        (self.state/'fixcount-1726').write_text('10')
        (self.state/'fix-round-limit').write_text('3')
        self.incident = self.state/'ESCALATE-1726'
        self.incident.write_text('1726 nochange-owner\n')
        self.row = dict(count=3, epoch=0, stopped=True, grant='', signature='', regate='')
        save(self.state/'pr-lifecycle-1726.json', self.row)

    def test_stopped_pilot_calls_owner_ask_with_shared_canonical_incident_once(self):
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
            continuation.ask_stopped(self.state, 1726)
            continuation.ask_stopped(self.state, 1726)
            # Repeated writes of the same incident do not re-ask.
            self.incident.write_text('1726 nochange-owner\n')
            continuation.ask_stopped(self.state, 1726)
        run.assert_called_once()
        command = run.call_args.args[0]
        self.assertEqual(command[0:2], ['bash', str(SUP/'owner-ask.sh')])
        self.assertEqual(command[3], continuation.question('Khalid9814/baloot-platform', 1726, 10, 3,
                         continuation.incident_digest(self.state, 1726)))
        marker, = self.state.glob('owner-continue-ask-*.json')
        self.assertEqual(json.loads(marker.read_text())['status'], 'sent')

    def test_current_lifecycle_incident_is_used_and_new_epoch_reasks(self):
        # Historical test identity retained: epoch-only metadata no longer reasks.
        self.row['incident_sha256'] = 'a'*64
        save(self.state/'pr-lifecycle-1726.json', self.row)
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([], 0)) as run:
            continuation.ask_stopped(self.state, 1726)
            self.row['epoch'] = 1
            save(self.state/'pr-lifecycle-1726.json', self.row)
            continuation.ask_stopped(self.state, 1726)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(run.call_args.args[0][3].endswith(' incident sha256='+'a'*64+'?'))

    def test_delivery_failure_marker_refuses_automatic_replay(self):
        def failed(command, **kwargs):
            import hashlib
            key,text=command[2:]
            row=dict(key=key,question=text,status='uncertain')
            (self.state/'owner-telegram-state.json').write_text(json.dumps(dict(questions={hashlib.sha256(key.encode()).hexdigest():row})))
            return subprocess.CompletedProcess([],1)
        with patch('subprocess.run', side_effect=failed) as run:
            with self.assertRaisesRegex(ValueError, 'uncertain'):
                continuation.ask_stopped(self.state, 1726)
            continuation.ask_stopped(self.state, 1726)
        run.assert_called_once()
        marker, = self.state.glob('owner-continue-ask-*.json')
        self.assertEqual(json.loads(marker.read_text())['status'], 'uncertain')

    def test_running_lifecycle_does_not_ask(self):
        self.row['stopped'] = False; save(self.state/'pr-lifecycle-1726.json', self.row)
        with patch('subprocess.run') as run:
            continuation.ask_stopped(self.state, 1726)
        run.assert_not_called()

    def test_prep_stop_hooks_ask_after_incident_write(self):
        text = read_prep((SUP.parent/'prep.sh'))
        for function in ['nochange_record_round', 'nochange_prelaunch']:
            from sup.tests.test_polish3_b1_prep import function as shell_function
            body = shell_function(function)
            self.assertIn('lifecycle ask-continue "$pr"', body)
            checkpoint_hook='repair_checkpoint_project "$pr"' if function=='nochange_record_round' else 'repair_checkpoint "$pr"'
            self.assertLess(body.index(checkpoint_hook), body.index('lifecycle ask-continue'))
        self.assertIn("owner_continuation.py' '$KW_S' '$pr'", text)


if __name__ == '__main__': unittest.main()
