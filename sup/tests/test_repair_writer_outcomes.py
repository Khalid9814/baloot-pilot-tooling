"""Hosted completion classification uses actual launcher receipts, never an exit code alone."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import unittest
from sup.tests.repair_round_fixture import RoundFixture, load
from repair_lifecycle.results import finished

SUP=Path(__file__).resolve().parents[1]


class Outcomes(RoundFixture,unittest.TestCase):
    def evidence(self,code=2,complete=True):
        root=self.state/'isolation';root.mkdir(exist_ok=True)
        (root/'command.json').write_text('{"fixture":"completed environment failure"}\n')
        receipt=dict(version=1,run_id='synthetic-run',mode='enforce',launcher_complete=complete,exit_code=code,
                     files={'command.json':hashlib.sha256((root/'command.json').read_bytes()).hexdigest()})
        (root/'receipt.json').write_text(json.dumps(receipt))
        log=self.state/'writer.log';log.write_text(f'ISOLATION mode=enforce run=synthetic-run evidence={root}\nfailed environment command\n')
        return log,root

    def test_definite_failed_writer_is_finished_while_timeout_and_partial_receipt_are_unknown(self):
        log,root=self.evidence()
        self.assertTrue(finished(log,0,2))
        self.assertFalse(finished(log,0,0))
        self.assertFalse(finished(log,0,124))
        (root/'command.json').write_text('substituted')
        self.assertFalse(finished(log,0,2))
        log,_=self.evidence(complete=False)
        self.assertFalse(finished(log,0,2))
        log.write_text('session id: a model banner is not nonzero completion proof\n')
        self.assertFalse(finished(log,0,2))

    def test_actual_shell_completion_does_not_confuse_gate_failure_with_unknown_writer(self):
        self.adopt();attempt=self.reserve();self.step(attempt)
        log,_=self.evidence()
        # The shell transport adapter writes the exact request for the actual
        # central transaction below; it cannot fabricate the launcher result.
        script='source '+shlex.quote(str(SUP/'prep/claims.sh'))+'\n'
        script+='git(){ printf "%s\\n" '+shlex.quote('a'*40)+'; }\n'
        script+='repair_rpc(){ printf "%s\\n" "$@" > "$S/request"; }\n'
        script+='REPAIR_WRITER_UNCERTAIN=1\nrepair_writer_finished "$S/writer.log" 0 2 && REPAIR_WRITER_UNCERTAIN=0\n'
        script+='TASK_INCIDENT=known-environment-failure; CODEX_RUN_RC=2\nrepair_round_complete 1\n'
        result=subprocess.run(['bash','-c',script],env=dict(os.environ,D=str(SUP.parent),S=str(self.state),W=str(self.state),REPAIR_ATTEMPT=attempt,REPAIR_ATTEMPT_PR='7'),capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        fields=(self.state/'request').read_text().splitlines()
        self.assertEqual(fields[:2],['round-complete','7'])
        payload=dict(part.split('=',1) for part in fields[2:])
        self.assertEqual(payload['status'],'completed')
        self.rpc('round-complete',**payload)
        self.claim(pid=121);self.credit([attempt])
        self.assertEqual(self.charged(),0)
        self.assertEqual(load(self.state,7)['rounds']['attempts'][0]['completion']['status'],'completed')
        self.assertTrue(log.exists())

    def gate_credit(self, attempt):
        from repair_lifecycle.regate import require
        from repair_lifecycle.records import digest
        from pr_lifecycle import save
        self.claim(pid=121);row,request=self.credit([attempt])
        require(self.state,7,row,digest(request))
        save(self.state/'pr-lifecycle-7.json',row,durable=True)

    def test_regate_observes_current_head_outside_mutex_and_rejects_payload_observations(self):
        import fcntl
        from unittest.mock import patch
        from primary_evidence import seal
        from pr_lifecycle import apply_locked
        self.adopt();attempt=self.reserve();self.step(attempt);self.complete(attempt)
        self.gate_credit(attempt)
        evidence=self.state/'evidence-7.md'
        evidence.write_text('fresh gate from actual sealed producer\n')
        seal(evidence,7,'a'*40,'new-environment-gate')
        payload=dict(head='a'*40,run='new-environment-gate',
                     sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        with self.assertRaisesRegex(ValueError,'code-owned pre-lock'):
            apply_locked(self.state,7,'round-regated',lease=self.lease,
                signature=json.dumps(payload).encode().hex(),_head_observation={'pr':7,'head':'a'*40})
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        def current(pr):
            self.assertEqual(pr,7)
            with (self.state/'.claimlock.mutex').open('a') as lock:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            return 'a'*40
        with patch('primary_evidence.current_head',side_effect=current) as remote:
            receipt=self.rpc('round-regated',**payload)
        remote.assert_called_once_with(7)
        self.assertFalse(receipt['round_receipt']['regate_required'])
        self.assertEqual(load(self.state,7)['credit_regated'][0]['result'],payload)

    def test_regate_observation_expired_during_mutex_wait_preserves_pending(self):
        from unittest.mock import patch
        from primary_evidence import seal
        self.adopt();attempt=self.reserve();self.step(attempt);self.complete(attempt)
        self.gate_credit(attempt)
        evidence=self.state/'evidence-7.md';evidence.write_text('fresh gate\n')
        seal(evidence,7,'a'*40,'new-gate')
        before=(self.state/'pr-lifecycle-7.json').read_bytes()
        with patch('primary_evidence.current_head',return_value='a'*40), \
             patch('repair_lifecycle.regate.time.monotonic',side_effect=[100.0,103.0]):
            with self.assertRaisesRegex(ValueError,'expired while waiting'):
                self.rpc('round-regated',head='a'*40,run='new-gate',
                         sha256=hashlib.sha256(evidence.read_bytes()).hexdigest())
        self.assertEqual((self.state/'pr-lifecycle-7.json').read_bytes(),before)
        self.assertTrue(load(self.state,7)['credit_regate'])
        self.assertFalse(load(self.state,7).get('credit_regated'))
