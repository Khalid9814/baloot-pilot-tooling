"""Both scheduler entrances share refusal, reservation and owner-resume policy."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from agreement_producer_parts import scheduling
import agreement_debate
import plan_remedy
from sup.tests import test_plan_remedy as fixtures


class SchedulerPolicy(unittest.TestCase):
    def fixture(self):
        fixture=fixtures.RemedyTests();fixture.setUp()
        self.addCleanup(fixture.stack.close);self.addCleanup(fixture.tmp.cleanup)
        fixture.a.count=3;fixture.a.plan_next_command_json=None
        fixture.request('AGREEMENT');fixture.evidence()
        fixture.stack.enter_context(patch('agreement_inputs.generate',return_value={}))
        return fixture

    def schedule(self,f):
        report=dict(f.report,result='AGREEMENT_REPORT',ready=[],first_executable=f.report['packet_requests'][0])
        result=SimpleNamespace(returncode=0,stdout=json.dumps(report))
        with patch.object(scheduling.subprocess,'run',return_value=result):
            return scheduling.scheduled(f.a,f.a.root)

    def test_advisory_production_cannot_bypass_governor(self):
        f=self.fixture();f.load.return_value=False
        self.assertEqual(self.schedule(f),0)
        f.child.assert_not_called();f.load.assert_called_once_with(f.a.state,'AGREEMENT','X1')

    def test_advisory_uses_prep_attempt_and_input_policy(self):
        f=self.fixture()
        self.assertEqual(self.schedule(f),0)
        command=f.child.call_args.args[0]
        self.assertIn('--slice-id',command);self.assertIn('--retry',command)
        attempts=list((f.a.state/'plan-remedy-attempts').glob('*.json'))
        self.assertTrue(attempts)
        self.assertTrue(all(json.loads(p.read_text())['status']=='succeeded' for p in attempts))

    def test_blocked_first_three_do_not_hide_runnable_fourth(self):
        f=self.fixture()
        for n in (2,3,4):
            if n==4:f.slices.append(dict(f.slices[0],slice_id='X4',order=4))
            f.request('AGREEMENT',n);f.evidence(n)
        f.load.side_effect=lambda state,remedy,sid:sid=='X4'
        self.assertEqual(self.schedule(f),0)
        self.assertEqual(f.child.call_args.args[4],'X4')
        self.assertEqual(f.child.call_count,1)

    def test_invalid_chooser_cannot_authorize_a_worker(self):
        f=self.fixture()
        with patch.object(scheduling.subprocess,'run',return_value=SimpleNamespace(returncode=2,stdout='{}',stderr='fixture chooser refusal')):
            with self.assertRaisesRegex(ValueError,'chooser failed.*fixture chooser refusal'):
                scheduling.scheduled(f.a,f.a.root)
        f.child.assert_not_called()

    def test_busy_prep_reservation_also_blocks_advisory(self):
        f=self.fixture()
        with plan_remedy.reservation(f.a.state,'OTHER'):
            self.assertEqual(self.schedule(f),0)
        f.child.assert_not_called()


class OwnerResume(unittest.TestCase):
    def test_verified_changed_answer_is_part_of_the_attempt_identity(self):
        f=fixtures.RemedyTests();f.setUp()
        self.addCleanup(f.stack.close);self.addCleanup(f.tmp.cleanup)
        f.request('AGREEMENT');evidence=f.evidence()
        f.stack.enter_context(patch('agreement_inputs.generate',return_value={}))
        signature=plan_remedy.digest(dict(slice=f.slices[0],evidence=evidence,base=f.base,plan_scope=f.scope))
        directory=f.a.agreements/'.rounds/X1'/('round-'+'a'*32);directory.mkdir(parents=True)
        (directory.parent/'last.json').write_text(json.dumps(dict(status='owner-decision',signature=signature,directory=str(directory))))
        selected=dict(choice='A',packet_sha256='a'*64,evidence_url='ledger:verified#L1',evidence_sha256='b'*64)
        with patch.object(agreement_debate,'selection',return_value=None):
            self.assertEqual(f.run_tick(),0);f.child.assert_not_called()
        with patch.object(agreement_debate,'selection',return_value=selected):
            self.assertEqual(f.run_tick(),0);self.assertEqual(f.child.call_count,1)
            self.assertEqual(f.run_tick(),0);self.assertEqual(f.child.call_count,1)
        changed=dict(selected,choice='B',packet_sha256='c'*64,evidence_sha256='d'*64)
        with patch.object(agreement_debate,'selection',return_value=changed):
            self.assertEqual(f.run_tick(),0);self.assertEqual(f.child.call_count,2)

    def test_stale_owner_selection_blocks_only_its_own_request(self):
        f=fixtures.RemedyTests();f.setUp()
        self.addCleanup(f.stack.close);self.addCleanup(f.tmp.cleanup)
        f.request('AGREEMENT');f.request('AGREEMENT',2)
        evidence=f.evidence();f.evidence(2)
        f.stack.enter_context(patch('agreement_inputs.generate',return_value={}))
        signature=plan_remedy.digest(dict(slice=f.slices[0],evidence=evidence,base=f.base,plan_scope=f.scope))
        directory=f.a.agreements/'.rounds/X1'/('round-'+'a'*32);directory.mkdir(parents=True)
        row=dict(status='owner-decision',signature=signature,directory=str(directory))
        (directory.parent/'last.json').write_text(json.dumps(row))
        with patch.object(agreement_debate,'selection',side_effect=ValueError('owner packet selection does not bind these candidate hashes')):
            self.assertEqual(f.run_tick(),0)
        self.assertEqual(f.child.call_count,1);self.assertEqual(f.child.call_args.args[4],'X2')
        self.assertEqual(json.loads((directory.parent/'last.json').read_text()),row)
        wait=json.loads((f.a.state/'plan-remedy-waits/X1.json').read_text())
        self.assertIn('selection refused',wait['reason'])
        self.assertIn('X1: WAITING_OWNER',f.logs())

    def test_forged_saved_directory_is_never_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(agreement_debate,'selection') as read:
                with self.assertRaisesRegex(ValueError,'unsafe pending'):
                    scheduling.owner_selection(dict(status='owner-decision',signature='x',directory='/elsewhere/round-x'),
                                               'x',Path(tmp),'X',object())
                read.assert_not_called()
