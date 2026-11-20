"""Offline canonical continuation requests; subprocess delivery is always injected."""
from sup.tests.support.prep_source import read_prep
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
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
            with self.assertRaisesRegex(ValueError, 'continuation delivery uncertain; operator reconciliation required'):
                continuation.ask_stopped(self.state, 1726)
        run.assert_called_once()
        marker, = self.state.glob('owner-continue-ask-*.json')
        self.assertEqual(json.loads(marker.read_text())['status'], 'uncertain')

    def _request(self):
        import hashlib
        checkpoint=10; allowance=3; incident=continuation.incident_digest(self.state,1726)
        identity=hashlib.sha256(f"{checkpoint}\n{allowance}\n{incident}".encode()).hexdigest()
        key=f'CONTINUE-1726-C{checkpoint}-{identity}'
        text=continuation.question('Khalid9814/baloot-platform',1726,checkpoint,allowance,incident)
        marker=self.state/f'owner-continue-ask-1726-{identity}.json'
        return key,text,marker

    def _outbox(self,key,text,status):
        import hashlib
        (self.state/'owner-telegram-state.json').write_text(json.dumps(dict(questions={
            hashlib.sha256(key.encode()).hexdigest():dict(key=key,question=text,status=status)})))

    def test_requesting_marker_without_outbox_retries_once(self):
        key,text,marker=self._request()
        marker.write_text(json.dumps(dict(key=key,question=text,status='requesting')))
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([],0)) as run:
            continuation.ask_stopped(self.state,1726)
        run.assert_called_once()
        self.assertEqual(json.loads(marker.read_text())['status'],'sent')

    def test_telegram_mutex_timeout_then_retry(self):
        from owner_record import locked as real_locked
        attempted=[False]
        @contextmanager
        def timeout_once(path):
            if str(path).endswith('.owner-telegram.lock') and not attempted[0]:
                attempted[0]=True
                raise TimeoutError('mutex timeout')
            with real_locked(path): yield
        with patch('owner_record.locked', side_effect=timeout_once), patch('subprocess.run', return_value=subprocess.CompletedProcess([],0)) as run:
            with self.assertRaises(TimeoutError): continuation.ask_stopped(self.state,1726)
            continuation.ask_stopped(self.state,1726)
        run.assert_called_once()
        marker, = self.state.glob('owner-continue-ask-*.json')
        self.assertEqual(json.loads(marker.read_text())['status'], 'sent')

    def test_answered_outbox_repairs_requesting_marker_without_send(self):
        key,text,marker=self._request()
        marker.write_text(json.dumps(dict(key=key,question=text,status='requesting')))
        self._outbox(key,text,'answered')
        with patch('subprocess.run') as run: continuation.ask_stopped(self.state,1726)
        run.assert_not_called()
        self.assertEqual(json.loads(marker.read_text())['status'],'sent')

    def test_reconciled_uncertain_marker_retries_once(self):
        key,text,marker=self._request()
        marker.write_text(json.dumps(dict(key=key,question=text,status='uncertain')))
        with patch('subprocess.run', return_value=subprocess.CompletedProcess([],0)) as run:
            continuation.ask_stopped(self.state,1726)
        run.assert_called_once()
        self.assertEqual(json.loads(marker.read_text())['status'], 'sent')

    def test_cli_timeout_is_one_line_without_traceback(self):
        with patch.object(sys, 'argv', ['owner_continuation.py', str(self.state), '1726']), \
             patch('subprocess.run', side_effect=subprocess.TimeoutExpired('owner-ask',60)), \
             patch('sys.stderr') as stderr, self.assertRaises(SystemExit) as exit_info:
            runpy.run_path(str(SUP/'owner_continuation.py'), run_name='__main__')
        self.assertEqual(exit_info.exception.code, 1)
        message = ''.join(call.args[0] for call in stderr.write.call_args_list)
        self.assertEqual(message.count('\n'), 1)
        self.assertIn('timed out', message)
        self.assertNotIn('Traceback', message)

    def test_timeout_then_sending_intent_refuses_without_resend(self):
        key,text,marker=self._request()
        with patch('subprocess.run', side_effect=subprocess.TimeoutExpired('owner-ask',60)) as run:
            with self.assertRaises(subprocess.TimeoutExpired): continuation.ask_stopped(self.state,1726)
        run.assert_called_once()
        self._outbox(key,text,'sending')
        with patch('subprocess.run') as retry:
            with self.assertRaisesRegex(ValueError,'continuation delivery uncertain; operator reconciliation required'):
                continuation.ask_stopped(self.state,1726)
        retry.assert_not_called()
        self.assertEqual(json.loads(marker.read_text())['status'],'uncertain')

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
