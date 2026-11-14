"""Focused prep remedy regressions; all commands and state are isolated."""
import argparse
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from sup.tests.support.prep_source import read_prep
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import plan_remedy as R
import plan_overlays
import plan_owner
import agreement_inputs
import governor_snapshot

ORIGINAL_LOAD_ALLOWED = R.load_allowed


class RemedyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.a = argparse.Namespace(root=root, state=root/'state', repo=root/'repo',
                                    plan=root/'plan.json', completions=root/'completions.tsv',
                                    evidence_dir=root/'inputs', agreements=root/'agreements',
                                    ledger=root/'ledger', chain=root/'chain')
        self.a.state.mkdir(); self.a.evidence_dir.mkdir()
        (root/'sup').mkdir()
        for name in R.AGREEMENT_TOOLING:
            (root/'sup'/name).write_text('# isolated tooling fixture\n')
        self.a.ledger.write_text('owner'); self.a.chain.write_text('chain')
        self.base = 'a'*40
        self.slices = [dict(slice_id='X'+str(n), order=n, title='Title '+str(n),
                            objective='Approved objective '+str(n), expected_files=['src/f.py'],
                            kind='PR', status='TODO', packet_state='TO_WRITE') for n in (1, 2, 3)]
        self.scope = dict(expected_files=['src/f.py'], evidence_url=None, error=None)
        self.report = dict(result='PACKET_REQUEST', slice_id='X1', packet_requests=[])
        self.stack = ExitStack(); self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks'}))
        self.load = self.stack.enter_context(patch.object(R, 'load_allowed', return_value=True))
        self.stack.enter_context(patch.object(plan_overlays, 'load_effective', return_value=dict(slices=self.slices)))
        self.owner = self.stack.enter_context(patch.object(plan_owner, 'Owner')).return_value
        self.stack.enter_context(patch.object(R, 'effective_expected_files', return_value=self.scope))
        self.stack.enter_context(patch.object(R.subprocess, 'check_output', return_value=self.base+'\n'))
        self.real_child = R.run_child
        self.child = self.stack.enter_context(patch.object(R, 'run_child', return_value=0))

    def request(self, remedy, n=1, raw=None, missing=False):
        path = self.a.state/'plan-packets'/f'X{n}.md'
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw if raw is not None else b'TASK_CODE: X1\nAPPROACH: agent choice\n')
        if missing:
            path.unlink()
        row = dict(slice_id='X'+str(n), request=remedy, packet=str(path), why='test')
        self.report['packet_requests'].append(row)
        return path

    def run_tick(self):
        return R.tick(self.report, self.a)

    def logs(self):
        return (self.a.root/'baloot-log.txt').read_text()

    def evidence(self, n=1):
        evidence = dict(owner_instructions=['source'], primary_evidence=['base'],
                        scope_constraints=['constraint'], open_questions=[])
        (self.a.evidence_dir/f'X{n}.json').write_text(json.dumps(evidence))
        return evidence

    def previous(self, status, signature):
        directory = self.a.agreements/'.rounds'/'X1'
        directory.mkdir(parents=True, exist_ok=True)
        (directory/'last.json').write_text(json.dumps(dict(status=status, signature=signature)))

    def test_first_eligible_in_plan_order_only_one_action(self):
        self.request('WRITE'); packet = self.request('DRY_RUN', 2); self.request('DRY_RUN', 3)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        command, env, fd, root, sid, timeout = self.child.call_args.args
        self.assertEqual(command, ['bash', str(self.a.root/'sup/packet-dryrun.sh'), str(packet)])
        self.assertEqual(sid, 'X2'); self.assertEqual(env['BALOOT_STATE'], str(self.a.state))
        self.assertIn('X1: WRITE SKIP packet exists', self.logs())
        self.assertIn('X2: DRY_RUN RESULT rc=0', self.logs())

    def test_unsupported_requests_do_not_run_commands_or_modify_packets(self):
        originals = [self.request(kind, n) for kind, n in [('PLAN_FIX', 1), ('MATERIALIZE', 2), ('REMEASURE', 3)]]
        before = [p.read_bytes() for p in originals]
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertEqual(before, [p.read_bytes() for p in originals])
        for kind in ('PLAN_FIX', 'MATERIALIZE', 'REMEASURE'):
            self.assertIn(kind+' WAITING_SUPERVISOR', self.logs())
        waits=list((self.a.state/'plan-remedy-waits').glob('*.json'))
        self.assertEqual(len(waits),3)
        for path in waits:
            row=json.loads(path.read_text())
            self.assertEqual(row['owner'],'supervisor')
            self.assertTrue(row['completion_criteria'])

    def test_write_generates_inputs_then_debate_creates_packet_once(self):
        packet = self.request('WRITE', missing=True)
        self.request('DRY_RUN', 2)
        # The producer creates its destination directory; remedy needs no stub.
        (self.a.state/'plan-packets'/'X2.md').unlink()
        packet.parent.rmdir()
        agreed = b'packet bytes from the agreement producer\n'
        def execute(command, env, fd, root, sid, timeout):
            self.assertEqual(sid, 'X1')
            self.assertEqual(command[command.index('--base')+1], self.base)
            self.assertFalse(os.path.lexists(packet))
            with R.reservation(self.a.state, 'other') as other:
                self.assertIsNone(other)
            if command[1] == str(self.a.root/'sup/agreement_inputs.py'):
                self.assertEqual(timeout, 300)
                self.evidence()
            else:
                self.assertEqual(command[:5], [sys.executable, str(self.a.root/'sup/agreement-producer.py'),
                                              '--slice-id', 'X1', '--retry'])
                self.assertEqual(timeout, 21600)
                for flag in ('plan', 'state', 'repo', 'completions', 'agreements', 'evidence_dir', 'ledger', 'chain'):
                    self.assertEqual(command[command.index('--'+flag.replace('_', '-'))+1], str(getattr(self.a, flag)))
                packet.parent.mkdir()
                packet.write_bytes(agreed)
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args_list[0].args[2], self.child.call_args_list[1].args[2])
        self.load.assert_called_once_with(self.a.state, 'AGREEMENT', 'X1')
        self.assertEqual(packet.read_bytes(), agreed)
        records = [json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').glob('*.json')]
        self.assertEqual(len(records), 2)
        self.assertTrue(all(r['request'] == 'AGREEMENT' and r['status'] == 'succeeded' for r in records))
        self.report['packet_requests'] = self.report['packet_requests'][:1]
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(packet.read_bytes(), agreed)

    def test_write_reuses_existing_inputs_without_overwrite(self):
        self.request('WRITE', missing=True)
        self.evidence()
        evidence_path = self.a.evidence_dir/'X1.json'
        before = evidence_path.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        self.assertEqual(evidence_path.read_bytes(), before)

    def test_write_never_rewrites_existing_packet(self):
        packet = self.request('WRITE')
        before = packet.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())
        self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])

    def test_write_preserves_packet_that_appears_during_input_generation(self):
        packet = self.request('WRITE', missing=True)
        def execute(*args):
            self.evidence()
            packet.write_bytes(b'concurrently installed agreement\n')
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(packet.read_bytes(), b'concurrently installed agreement\n')
        self.assertIn('WRITE SKIP packet appeared before debate', self.logs())
        records = [json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').glob('*.json')]
        self.assertTrue(all(r['status'] == 'succeeded' and r['rc'] == 0 for r in records))

    def test_write_generator_failure_stops_before_debate_and_next_request(self):
        self.request('WRITE', missing=True); self.request('DRY_RUN', 2)
        for outcome, rc in ((7, 7), (subprocess.TimeoutExpired('generator', 1), 1), (0, 1)):
            with self.subTest(outcome=outcome):
                self.child.reset_mock()
                self.child.side_effect = outcome if isinstance(outcome, Exception) else None
                self.child.return_value = outcome
                self.assertEqual(self.run_tick(), rc)
                self.child.assert_called_once()
                self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement_inputs.py'))
                self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])

    def test_write_uses_agreement_yellow_starvation_gate_and_deferral_key(self):
        self.request('WRITE', missing=True); self.evidence()
        self.load.side_effect = ORIGINAL_LOAD_ALLOWED
        with patch.object(governor_snapshot, 'decision', return_value=dict(level='yellow')):
            with patch.object(R.time, 'time', return_value=100):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_not_called()
            deferred = json.loads((self.a.state/'plan-remedy-deferred.json').read_text())
            self.assertEqual(deferred, {'X1:AGREEMENT': 100})
            with patch.object(R.time, 'time', return_value=100+R.STARVATION_SECONDS):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_called_once()
            self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
            self.assertEqual(json.loads((self.a.state/'plan-remedy-deferred.json').read_text()), {})

    def test_write_missing_path_keeps_path_and_plan_state_guards(self):
        packet = self.request('WRITE', missing=True)
        self.report['packet_requests'][0]['packet'] = str(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_tick()
        self.report['packet_requests'][0]['packet'] = str(packet)
        packet.symlink_to(packet.parent/'missing-target')
        with self.assertRaisesRegex(ValueError, 'non-symlink'):
            self.run_tick()
        packet.unlink()
        self.slices[0]['packet_state'] = 'EXISTING'
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertFalse(packet.exists())

    def test_failed_input_never_retried_but_packet_change_is_new_input(self):
        packet = self.request('DRY_RUN')
        self.child.return_value = 2
        self.assertEqual(self.run_tick(), 2)
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()
        packet.write_bytes(packet.read_bytes()+b'new agent content\n')
        self.assertEqual(self.run_tick(), 2); self.assertEqual(self.child.call_count, 2)
        records = [json.loads(p.read_text()) for p in (self.a.state/'plan-remedy-attempts').iterdir()]
        self.assertTrue(all(row['status'] == 'semantic-refusal' and row['rc'] == 2 for row in records))

    def test_exception_records_failure_and_does_not_continue_to_second_remedy(self):
        self.request('DRY_RUN'); self.request('DRY_RUN', 2)
        self.child.side_effect = subprocess.TimeoutExpired('stub', 1)
        self.assertEqual(self.run_tick(), 1)
        self.child.assert_called_once()  # failure cannot fall through within a tick
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)  # both failed inputs are now fenced
        self.assertEqual(self.child.call_count, 2)  # next eligible slice on next tick
        self.assertIn('X1: DRY_RUN RESULT rc=1', self.logs())

    def test_hash_is_reserved_before_command_to_cover_crash(self):
        self.request('DRY_RUN')
        def execute(*args):
            records = list((self.a.state/'plan-remedy-attempts').iterdir())
            self.assertEqual(len(records), 2)
            self.assertTrue(all(json.loads(p.read_text())['status'] == 'running' for p in records))
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)

    def test_rewrite_preserves_agent_sections_and_uses_shared_derivations(self):
        authored = (b'APPROACH: chosen by agents\n  exact indentation\n\nRISKS: kept\n'
                    b'PR_BODY: retain: punctuation\nMEASURED_BASE: '+self.base.encode()+b'\n\nfree prose\n')
        packet = self.request('REWRITE', raw=b'TASK_CODE: wrong\nBASE_BRANCH: old\n'+authored)
        with patch.object(R, 'pilot_branches', return_value=dict(BASE_BRANCH='shared', WORK_BRANCH='shared/work')) as branches:
            self.assertEqual(self.run_tick(), 0)
        branches.assert_called_once_with('X1')
        result = packet.read_bytes()
        self.assertTrue(result.endswith(authored))
        for line in ('ISSUE_NUMBER: 1527', 'TASK_CODE: X1', 'TASK_TITLE: Title 1',
                     'OBJECTIVE: Approved objective 1', 'BASE_BRANCH: shared',
                     'WORK_BRANCH: shared/work', 'EXPECTED_FILES: ["src/f.py"]'):
            self.assertIn((line+'\n').encode(), result)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][-1], str(packet))

    def test_amend_preserves_original_and_runs_debate_once_per_failed_input(self):
        self.slices[0]['packet_state']='EXISTING_NEEDS_AMEND'
        authored = b'APPROACH: keep\nRISKS: keep too\n'
        packet = self.request('AMEND', raw=b'TASK_CODE: wrong\nTASK_CODE: duplicate\n'+authored)
        before=packet.read_bytes();self.evidence()
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(packet.read_bytes(),before)
        self.assertIn('agreement-producer.py',self.child.call_args.args[0][1])
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()

    def test_ambiguous_multiline_admin_and_agent_only_repairs_are_left_to_supervisor(self):
        packet = self.request('REWRITE', raw=b'OBJECTIVE: old\nagent prose\nAPPROACH: kept\n')
        before = packet.read_bytes()
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)
        self.assertIn('ambiguous multiline', self.logs())
        packet.write_bytes(R.administrative_packet(b'APPROACH: kept\n', self.slices[0], self.scope))
        self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
        self.assertIn('no pilot-derived field changes', self.logs())

    def test_bad_effective_scope_does_not_modify_packet(self):
        self.slices[0]['packet_state']='EXISTING_NEEDS_AMEND'
        packet = self.request('AMEND'); before = packet.read_bytes()
        self.scope['error'] = 'owner scope invalid'
        self.run_tick(); self.child.assert_not_called()
        self.assertEqual(packet.read_bytes(), before)

    def test_agreement_generates_missing_inputs_then_runs_same_slice_before_next_request(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        generated = []
        def execute(command, env, fd, root, sid, timeout):
            self.assertEqual(sid, 'X1')
            self.assertEqual(env['BALOOT_STATE'], str(self.a.state))
            self.assertEqual(env['PILOT_REPO'], str(self.a.repo))
            with R.reservation(self.a.state, 'other') as other:
                self.assertIsNone(other)  # both stages retain the same lock
            self.assertEqual(command[command.index('--base')+1], self.base)
            if len(generated) == 0:
                self.assertEqual(command[:4], [sys.executable, str(self.a.root/'sup/agreement_inputs.py'), '--slice-id', 'X1'])
                for flag, value in (('--tasks', self.a.plan.parent), ('--repo', self.a.repo),
                                    ('--state', self.a.state), ('--output-dir', self.a.evidence_dir)):
                    self.assertEqual(command[command.index(flag)+1], str(value))
                generated.append(self.evidence())
            else:
                self.assertEqual(command[1], str(self.a.root/'sup/agreement-producer.py'))
                records = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
                self.assertEqual(len(records), 2)  # semantic fence + tooling-bound receipt
                self.assertEqual(json.loads(records[0].read_text())['status'], 'running')
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args_list[0].args[2], self.child.call_args_list[1].args[2])
        self.assertIn('AGREEMENT INPUTS EXEC', self.logs())
        self.assertIn('AGREEMENT INPUTS RESULT rc=0', self.logs())
        self.assertIn('X1: AGREEMENT RESULT rc=0', self.logs())

    def test_existing_inputs_are_consumed_without_generator_or_overwrite(self):
        self.request('AGREEMENT'); self.evidence()
        path = self.a.evidence_dir/'X1.json'; before = path.read_bytes()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        self.assertEqual(path.read_bytes(), before)

    def test_generation_failure_or_missing_output_never_starts_debate_or_next_request(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        for outcome, rc in ((7, 7), (subprocess.TimeoutExpired('generator', 1), 1), (0, 1)):
            with self.subTest(outcome=outcome):
                self.child.reset_mock()
                self.child.side_effect = outcome if isinstance(outcome, Exception) else None
                self.child.return_value = outcome
                self.assertEqual(self.run_tick(), rc)
                self.child.assert_called_once()
                self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement_inputs.py'))
                self.assertEqual(list((self.a.state/'plan-remedy-attempts').iterdir()), [])
                self.assertIn('AGREEMENT INPUTS RESULT rc='+str(rc), self.logs())
        self.assertIn('generator did not create agreement inputs', self.logs())

    def test_absent_input_generation_uses_existing_host_load_and_lock_gates(self):
        self.request('AGREEMENT')
        with patch.object(R, 'load_allowed', return_value=False):
            self.assertEqual(self.run_tick(), 0)
        with patch.dict(os.environ, {'BALOOT_HOST': 'sknana'}):
            self.assertEqual(self.run_tick(), 0)
        for lock_name in ('.claimlock.mutex', 'plan-remedy.lock'):
            with (self.a.state/lock_name).open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertEqual(self.run_tick(), 0)
        self.child.assert_not_called()
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())

    def test_generated_questions_are_sent_verbatim_instead_of_debate(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        question = 'X1: هل نعتمد "المصدر"؟  $(touch /tmp/never) `literal`  '
        def execute(command, env, fd, root, sid, timeout):
            if command[1] == str(self.a.root/'sup/agreement_inputs.py'):
                evidence = self.evidence(); evidence['open_questions'] = [question]
                (self.a.evidence_dir/'X1.json').write_text(json.dumps(evidence))
            else:
                self.assertEqual(command[:2], ['bash', str(self.a.root/'sup/owner-ask.sh')])
                self.assertEqual(command[3], question)
                self.assertIn('X1', command[2])
                self.assertTrue(command[2].endswith(R.hashlib.sha256(question.encode()).hexdigest()))
                with R.reservation(self.a.state, 'other') as other:
                    self.assertIsNone(other)
            return 0
        self.child.side_effect = execute
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertIn(question, self.logs().replace('\\"', '"'))
        self.assertIn('AGREEMENT OWNER-ASK RESULT rc=0', self.logs())
        self.child.side_effect = None
        self.assertEqual(self.run_tick(), 0)  # unchanged X1 is fenced; X2 runs next
        self.assertEqual(self.child.call_count, 3)
        self.assertEqual(self.child.call_args.args[4], 'X2')

    def test_existing_questions_override_unchanged_escalation_and_all_are_sent(self):
        self.request('AGREEMENT')
        evidence = self.evidence(); evidence['open_questions'] = ['X1: exact first?', 'X1: exact second?']
        (self.a.evidence_dir/'X1.json').write_text(json.dumps(evidence))
        signature = R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('escalated', signature)
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual([call.args[0][3] for call in self.child.call_args_list], evidence['open_questions'])
        for call in self.child.call_args_list:
            self.assertEqual(call.args[0][:2], ['bash', str(self.a.root/'sup/owner-ask.sh')])
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)

    def test_failed_or_uncertain_owner_send_is_logged_fenced_and_never_debated(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        evidence = self.evidence(); evidence['open_questions'] = ['X1: first?', 'X1: second?']
        (self.a.evidence_dir/'X1.json').write_text(json.dumps(evidence))
        self.child.side_effect = [0, subprocess.TimeoutExpired('owner-ask', 1)]
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.child.call_count, 2)
        records = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
        self.assertEqual(len(records), 2)  # semantic fence + tooling-bound receipt
        record = json.loads(records[0].read_text())
        self.assertEqual((record['status'], record['rc']), ('failed', 1))
        self.assertIn('AGREEMENT ERROR', self.logs())
        self.child.side_effect = None
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 3)
        self.assertEqual(self.child.call_args.args[4], 'X2')

    def test_malformed_questions_cannot_fall_through_to_debate(self):
        self.request('AGREEMENT')
        for questions in ('a question', [None], [dict(text='question')]):
            with self.subTest(questions=questions):
                evidence = self.evidence(); evidence['open_questions'] = questions
                (self.a.evidence_dir/'X1.json').write_text(json.dumps(evidence))
                with self.assertRaisesRegex(ValueError, 'open_questions must be a list of strings'):
                    self.run_tick()
                self.child.assert_not_called()

    def test_nonzero_owner_send_preserves_rc_and_stops_remaining_questions(self):
        self.request('AGREEMENT')
        evidence = self.evidence(); evidence['open_questions'] = ['X1: first?', 'X1: second?']
        (self.a.evidence_dir/'X1.json').write_text(json.dumps(evidence))
        self.child.return_value = 9
        self.assertEqual(self.run_tick(), 9)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[0][3], 'X1: first?')
        self.assertIn('AGREEMENT OWNER-ASK RESULT rc=9', self.logs())
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()

    def test_generation_and_dispatch_with_real_children_in_temporary_root(self):
        self.request('AGREEMENT')
        scripts = self.a.root/'sup'
        (scripts/'agreement_inputs.py').write_text(
            'import argparse, json, os\nfrom pathlib import Path\n'
            'p = argparse.ArgumentParser()\n'
            'p.add_argument("--refresh", action="store_true")\n'
            'for flag in ("slice-id", "base", "repo", "tasks", "state", "output-dir"):\n'
            '    p.add_argument("--"+flag, required=True)\n'
            'a = p.parse_args()\n'
            'data = {"owner_instructions": [], "open_questions": json.loads(os.environ["REMEDY_TEST_QUESTIONS"])}\n'
            '(Path(a.output_dir)/(a.slice_id+".json")).write_text(json.dumps(data))\n'
            'print("generated for base="+a.base)\n')
        (scripts/'agreement-producer.py').write_text(
            'import os\nfrom pathlib import Path\n'
            '(Path(os.environ["BALOOT_STATE"])/"producer-ran").write_text("yes")\n'
            'print("isolated debate stub")\n')
        (scripts/'owner-ask.sh').write_text(
            'printf \'%s\' "$2" > "$BALOOT_STATE/owner-question"\n'
            'echo "isolated owner channel stub"\n')
        self.child.side_effect = self.real_child
        for questions in ([], ['X1: exact "question" بالعربية؟  $literal  ']):
            with self.subTest(questions=questions), patch.dict(os.environ, {'REMEDY_TEST_QUESTIONS': json.dumps(questions)}):
                (self.a.evidence_dir/'X1.json').unlink(missing_ok=True)
                (self.a.state/'producer-ran').unlink(missing_ok=True)
                self.assertEqual(self.run_tick(), 0)
                self.assertEqual((self.a.state/'producer-ran').exists(), not bool(questions))
                if questions:
                    self.assertEqual((self.a.state/'owner-question').read_text(), questions[0])
                    self.assertIn('isolated owner channel stub', self.logs())
                else:
                    self.assertIn('isolated debate stub', self.logs())
                self.assertIn('generated for base='+self.base, self.logs())

    def test_current_owner_decision_and_unchanged_escalation_are_never_retried(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        signature = R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        for status in ('owner-decision', 'escalated'):
            with self.subTest(status=status):
                self.previous(status, signature)
                self.assertEqual(self.run_tick(), 0); self.child.assert_not_called()
                self.assertIn('SKIP unchanged agreement '+status, self.logs())

    def test_changed_signature_can_retry_escalation_or_old_owner_decision(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('escalated', 'old')
        self.assertEqual(self.run_tick(), 0)
        command = self.child.call_args.args[0]
        self.assertEqual(command[:5], [sys.executable, str(self.a.root/'sup/agreement-producer.py'), '--slice-id', 'X1', '--retry'])
        self.assertIn('--evidence-dir', command); self.assertIn('--base', command)
        self.assertEqual(self.run_tick(), 0); self.child.assert_called_once()

    def test_old_owner_decision_with_changed_inputs_can_start_fresh_round(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('owner-decision', 'old')
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertIn('--retry', self.child.call_args.args[0])

    def test_admitted_later_slice_still_remedies_first_earlier_request(self):
        self.request('DRY_RUN')
        self.report.update(result='ADMIT', slice=dict(slice_id='X2'))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[4], 'X1')

    def test_deferred_heavy_slice_does_not_starve_later_dry_run(self):
        self.request('AGREEMENT'); self.request('DRY_RUN', 2)
        self.load.side_effect = lambda state, remedy, sid: remedy == 'DRY_RUN'
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.child.call_args.args[4], 'X2')
        self.assertFalse((self.a.evidence_dir/'X1.json').exists())
        self.assertIn('X1: SKIP governor', self.logs())

    def test_yellow_starvation_guard_runs_one_heavy_action_under_lock(self):
        self.request('AGREEMENT'); self.evidence()
        self.request('REWRITE', 2)
        self.load.side_effect = ORIGINAL_LOAD_ALLOWED
        with patch.object(governor_snapshot, 'decision', return_value=dict(level='yellow')):
            with patch.object(R.time, 'time', return_value=100):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_not_called()
            def execute(*args):
                with R.reservation(self.a.state, 'other') as fd:
                    self.assertIsNone(fd)
                return 0
            self.child.side_effect = execute
            with patch.object(R.time, 'time', return_value=100+R.STARVATION_SECONDS):
                self.assertEqual(self.run_tick(), 0)
            self.child.assert_called_once()
            deferred = json.loads((self.a.state/'plan-remedy-deferred.json').read_text())
            self.assertNotIn('X1:AGREEMENT', deferred)
            self.assertIn('X2:REWRITE', deferred)

    def test_tooling_changes_retry_failed_agreement_once_per_digest(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('failed', 'old')
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)
        for n, name in enumerate(R.AGREEMENT_TOOLING, 2):
            with self.subTest(tool=name):
                path = self.a.root/'sup'/name
                path.write_text(path.read_text()+'# tooling repaired\n')
                self.assertEqual(self.run_tick(), 1)
                self.assertEqual(self.run_tick(), 0)
                self.assertEqual(self.child.call_count, n)

    def test_tooling_change_cannot_retry_unknown_or_successful_agreement_outcome(self):
        self.request('AGREEMENT'); self.evidence(); self.previous('failed', 'old')
        self.assertEqual(self.run_tick(), 0)
        receipts = list((self.a.state/'plan-remedy-attempts').glob('*.json'))
        for status in ('running', 'succeeded'):
            with self.subTest(status=status):
                for receipt in receipts:
                    record = json.loads(receipt.read_text()); record['status'] = status
                    receipt.write_text(json.dumps(record))
                path = self.a.root/'sup/isolate.py'
                path.write_text(path.read_text()+'# changed\n')
                self.assertEqual(self.run_tick(), 0)
                self.child.assert_called_once()

    def test_legacy_failed_receipt_gets_one_tooling_bound_retry(self):
        packet = self.request('AGREEMENT'); evidence = self.evidence()
        signature = R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('failed', signature)
        identity = dict(slice=self.slices[0], request='AGREEMENT',
                        packet=R.hashlib.sha256(packet.read_bytes()).hexdigest(),
                        scope=self.scope, base=self.base, evidence=evidence,
                        ledger=R.hashlib.sha256(self.a.ledger.read_bytes()).hexdigest(),
                        chain=R.hashlib.sha256(self.a.chain.read_bytes()).hexdigest())
        attempts = self.a.state/'plan-remedy-attempts'; attempts.mkdir()
        legacy = attempts/(R.digest(identity)+'.json')
        legacy.write_text(json.dumps(dict(status='failed', rc=1)))
        self.child.return_value = 1
        self.assertEqual(self.run_tick(), 1)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(json.loads(legacy.read_text()), dict(status='failed', rc=1))
        record = next(json.loads(p.read_text()) for p in attempts.glob('*.json') if p != legacy)
        self.assertEqual(record['tooling'], R.agreement_tooling(self.a.root))
        self.assertRegex(record['agreement_signature'], r'^[0-9a-f]{64}$')

    def test_tooling_change_retries_preinput_error_escalation_but_holds_disagreement(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        signature = R.digest(dict(slice=self.slices[0], evidence=evidence, base=self.base, plan_scope=self.scope))
        self.previous('escalated', signature)
        last = self.a.agreements/'.rounds'/'X1'/'last.json'
        previous = json.loads(last.read_text())
        previous.update(rounds=[dict(status='failed', files={})], reason='invalid evidence extract')
        last.write_text(json.dumps(previous))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        previous['rounds'][0]['files']['inputs.md'] = 'fixed inputs'
        previous['reason'] = 'Codex did not explicitly assent to the final bytes'
        last.write_text(json.dumps(previous))
        (self.a.root/'sup/isolate.py').write_text('# repaired again\n')
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        self.previous('owner-decision', signature)
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()

    def test_verified_answer_refreshes_existing_inputs_and_unfences_owner_ask(self):
        self.request('AGREEMENT'); evidence = self.evidence()
        question, answer = 'X1: Which source?', 'Use the measured trace, including العربية.'
        evidence['open_questions'] = [question]
        path = self.a.evidence_dir/'X1.json'; path.write_text(json.dumps(evidence))
        self.owner.blocks.return_value = []
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/owner-ask.sh'))
        self.assertEqual(self.run_tick(), 0)
        self.child.assert_called_once()
        block = ('- 2026-11-12T01:02:03Z OWNER chat '+agreement_inputs.question_key('X1', question)+
                 ' Question: «'+question+'» Answer verbatim: «'+answer+'»')
        self.owner.blocks.return_value = [('10-10', block)]
        self.owner.block.return_value = block
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)
        self.assertEqual(self.child.call_args.args[0][1], str(self.a.root/'sup/agreement-producer.py'))
        refreshed = json.loads(path.read_text())
        self.assertEqual(refreshed['open_questions'], [])
        self.assertIn(dict(source='ledger:2026-11-12T01:02:03Z#L10', verbatim=block), refreshed['owner_instructions'])
        self.assertEqual(self.run_tick(), 0)
        self.assertEqual(self.child.call_count, 2)

    def test_no_work_when_busy_hot_or_other_host(self):
        self.request('DRY_RUN')
        with patch.object(R, 'load_allowed', return_value=False):
            self.run_tick()
        with patch.dict(os.environ, {'BALOOT_HOST': 'sknana'}):
            self.run_tick()
        with (self.a.state/'.claimlock.mutex').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.run_tick()
        self.child.assert_not_called()
        self.assertIn('SKIP governor', self.logs()); self.assertIn('lock busy', self.logs())

    def test_symlink_or_different_request_packet_refused(self):
        packet = self.request('DRY_RUN')
        packet.unlink(); packet.symlink_to(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'non-symlink'):
            self.run_tick()
        packet.unlink(); packet.write_text('valid')
        self.report['packet_requests'][0]['packet'] = str(self.a.ledger)
        with self.assertRaisesRegex(ValueError, 'differs'):
            self.run_tick()
        self.child.assert_not_called()


class BoundaryTests(unittest.TestCase):
    def test_parser_consumes_only_this_calls_full_packet_request_result(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'stderr'
            path.write_text('warning\nplan-next: '+json.dumps(dict(result='PACKET_REQUEST', packet_requests=[]))+'\n')
            self.assertEqual(R.report_from_prep(path)['result'], 'PACKET_REQUEST')
            for result in ('ERROR', 'NONE', 'NOT_EXECUTABLE'):
                path.write_text('plan-next: '+json.dumps(dict(result=result))+'\n')
                self.assertEqual(R.report_from_prep(path), {})

    def test_lock_metadata_heartbeat_and_lifetime_including_inherited_child(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            with R.reservation(state, 'X') as fd:
                row = json.loads((state/'plan-remedy.lock').read_text())
                self.assertEqual(row['pid'], os.getpid()); self.assertEqual(row['slice_id'], 'X')
                self.assertLess(abs(row['heartbeat']-time.time()), 2)
                with R.reservation(state, 'other') as second:
                    self.assertIsNone(second)
                child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'], pass_fds=(fd,))
            try:
                with R.reservation(state, 'other-host') as second:
                    self.assertIsNone(second)  # orphan child still fences a new host/tick
            finally:
                child.terminate(); child.wait(timeout=5)
            with R.reservation(state, 'next') as next_fd:
                self.assertIsNotNone(next_fd)

    def test_governor_snapshot_and_live_load_threshold(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(os, 'getloadavg', side_effect=AssertionError('governor owns load math')):
            state = Path(directory)
            for level in ('green', 'yellow', 'red'):
                with self.subTest(level=level), patch.object(governor_snapshot, 'decision', return_value=dict(level=level)):
                    self.assertEqual(R.load_allowed(state, 'DRY_RUN', 'X'), level != 'red')
                    for remedy in ('AGREEMENT', 'REWRITE', 'AMEND'):
                        self.assertEqual(R.load_allowed(state, remedy, 'X'), level == 'green')
            with patch.object(R.time, 'time', return_value=time.time()+2*R.STARVATION_SECONDS):
                with patch.object(governor_snapshot, 'decision', return_value=dict(level='red')):
                    self.assertFalse(R.load_allowed(state, 'AGREEMENT', 'X'))
                with patch.object(governor_snapshot, 'decision', return_value=dict(level='yellow')):
                    self.assertTrue(R.load_allowed(state, 'AGREEMENT', 'X'))
            # The actual API maps missing/stale observations to red.
            self.assertFalse(R.load_allowed(state, 'DRY_RUN', 'X'))

    def test_heartbeat_advances_while_reservation_is_held(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(R, 'HEARTBEAT_SECONDS', 0.01):
            state = Path(directory)
            with R.reservation(state, 'X'):
                first = json.loads((state/'plan-remedy.lock').read_text())['heartbeat']
                deadline = time.monotonic()+2
                advanced = False
                while time.monotonic() < deadline:
                    time.sleep(0.005)
                    try:
                        latest = json.loads((state/'plan-remedy.lock').read_text())
                    except json.JSONDecodeError:
                        continue  # metadata is advisory; flock is authoritative
                    if latest['heartbeat'] > first:
                        advanced = True
                        break
                self.assertTrue(advanced)

    def test_timeout_kills_child_and_releases_lock_after_reaping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with R.reservation(root, 'X') as fd:
                with self.assertRaises(subprocess.TimeoutExpired):
                    R.run_child([sys.executable, '-c', 'import time; time.sleep(30)'],
                                dict(os.environ), fd, root, 'X', 0.05)
            with R.reservation(root, 'next') as fd:
                self.assertIsNotNone(fd)

    def test_child_output_is_attributed_and_nonzero_rc_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with R.reservation(root, 'X') as fd:
                rc = R.run_child([sys.executable, '-c', 'print("stub result"); raise SystemExit(2)'],
                                 dict(os.environ), fd, root, 'X', 5)
            self.assertEqual(rc, 2)
            self.assertIn('[plan-remedy] X: stub result', (root/'baloot-log.txt').read_text())

    def test_prep_hook_consumes_existing_plan_result_before_admission_branch(self):
        prep = read_prep((Path(__file__).resolve().parents[2]/'prep.sh'))
        branch = prep.split('  PLAN_NEXT=$(nice -n 15 python3', 1)[1].split('\nfi\n', 1)[0]
        self.assertIn('sup/plan_remedy.py', branch)
        self.assertIn('--report "$S/plan-next-action.json"', branch)
        self.assertIn('--selection "$PLAN_NEXT" --chooser-rc "$_plan_next_rc"', branch)
        self.assertLess(branch.index('sup/plan_remedy.py'), branch.index("printf 'NO_TASK:"))

    def test_durable_report_is_bound_to_this_chooser_selection_and_rc(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'action.json'
            report = dict(result='ADMIT', slice=dict(slice_id='LATER'), packet_requests=[dict(slice_id='EARLIER')])
            path.write_text(json.dumps(dict(details=report)))
            self.assertEqual(R.report_from_prep(path, 'LATER', 0), report)
            for selected, rc in [('OTHER', 0), ('NO_TASK', 1), ('LATER', 2), ('LATER', 137)]:
                self.assertEqual(R.report_from_prep(path, selected, rc), {})
            report.update(result='PACKET_REQUEST')
            path.write_text(json.dumps(dict(details=report)))
            self.assertEqual(R.report_from_prep(path, 'NO_TASK', 1), report)
            self.assertEqual(R.report_from_prep(path, 'NO_TASK', 2), {})


if __name__ == '__main__':
    unittest.main()
