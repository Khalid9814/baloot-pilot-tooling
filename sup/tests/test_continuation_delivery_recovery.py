"""F05: recover known-undelivered requests without replaying ambiguous sends."""
import hashlib
import json
import subprocess
import unittest
from unittest.mock import patch
from sup.tests import test_owner_continuation as fixture


class ContinuationDeliveryRecovery(unittest.TestCase):
    setUp=fixture.Requests.setUp

    def ask(self):fixture.continuation.ask_stopped(self.state,1726)

    def marker(self):return next(self.state.glob('owner-continue-ask-*.json'))

    def outbox(self,status):
        row=json.loads(self.marker().read_text());row['status']=status
        (self.state/'owner-telegram-state.json').write_text(json.dumps(dict(questions={hashlib.sha256(row['key'].encode()).hexdigest():row})))

    def test_failure_before_outbox_intent_retries_same_key(self):
        with patch('subprocess.run',side_effect=[subprocess.CompletedProcess([],1),subprocess.CompletedProcess([],0)]) as run:
            with self.assertRaises(ValueError):self.ask()
            self.ask();self.ask()
        self.assertEqual(run.call_count,2)
        self.assertEqual(run.call_args_list[0].args[0],run.call_args_list[1].args[0])
        self.assertEqual(json.loads(self.marker().read_text())['status'],'sent')

    def test_crash_after_marker_before_child_start_recovers(self):
        with patch('subprocess.run',side_effect=OSError('could not start')):
            with self.assertRaises(OSError):self.ask()
        with patch('subprocess.run',return_value=subprocess.CompletedProcess([],0)) as run:self.ask()
        run.assert_called_once()

    def test_sent_outbox_repairs_uncertain_marker_without_resend(self):
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired('owner-ask',60)):
            with self.assertRaises(subprocess.TimeoutExpired):self.ask()
        self.outbox('sent')
        with patch('subprocess.run') as run:self.ask()
        run.assert_not_called()
        self.assertEqual(json.loads(self.marker().read_text())['status'],'sent')

    def test_existing_sending_or_uncertain_intent_never_replays(self):
        with patch('subprocess.run',side_effect=OSError('crash')):
            with self.assertRaises(OSError):self.ask()
        for status in ('sending','uncertain'):
            self.outbox(status)
            # Never replayed, and never silent: every call reports the uncertain delivery (A3-09).
            with patch('subprocess.run') as run, self.assertRaisesRegex(ValueError,'uncertain'):self.ask()
            run.assert_not_called()

    def test_corrupt_outbox_is_not_treated_as_absence(self):
        (self.state/'owner-telegram-state.json').write_text('{bad')
        with patch('subprocess.run') as run, self.assertRaises(ValueError):self.ask()
        run.assert_not_called()


if __name__=='__main__':unittest.main()
