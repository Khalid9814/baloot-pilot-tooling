"""Agent-authored clarification state and consumer regressions."""
# LIBRARY_ADMISSION: CLI subprocess | stdlib subprocess 3.12 | run/sys.executable | docs receipt 2026-11-24 | this test
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
import agreement_inputs
import owner_telegram
import plan_remedy
from owner_telegram_parts import clarification
from sup.tests.support.clarification_round2 import ClarificationRound2Methods

class FakeTransport:
    def __init__(self):
        self.calls = []
        self.updates = []

    def __call__(self, method, payload):
        self.calls.append((method, payload))
        if method == 'getUpdates':
            updates, self.updates = self.updates, []
            return updates
        if method == 'sendMessage':
            return dict(message_id=71, chat=dict(id=123), text=payload['text'])
        return []


class Clarification(ClarificationRound2Methods, unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def owner_answer(self, key, question, answer, line):
        block = ('- 2026-11-25T00:00:00Z OWNER chat ' + key +
                 ' TELEGRAM update_id=' + str(line) + ' message_id=' + str(line + 70) +
                 ' from=123 raw_sha256=' + 'a' * 64 + ' question_sha256=' +
                 hashlib.sha256(question.encode()).hexdigest() +
                 ' Question: «' + question + '» Answer verbatim: «' + answer + '»')
        reference = 'ledger:2026-11-25T00:00:00Z#L' + str(line)

        class Owner:
            read_file = None

            def blocks(inner):
                return [(str(line) + '-' + str(line), block)]

            def block(inner, requested):
                if requested != reference:
                    raise ValueError('wrong receipt')
                return block

        Owner.state = self.root
        return Owner(), block, reference

    def clarified_parent(self, question):
        key = agreement_inputs.question_key('S1', question)
        owner, block, reference = self.owner_answer(key, question, 'the old answer', 1)
        child_question = clarification.child_question(dict(question=question), 'ما المعيار؟')
        parent = dict(id='parent-id', key=key, question=question, status='answered',
                      receipt=dict(reference=reference), clarification=dict(
                          parent_id='parent-id', parent_key=key, parent_question=question,
                          parent_question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                          parent_receipt=reference, child_key='child-key',
                          child_question=child_question,
                          child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest(),
                          child_delivery='pending'))
        (self.root / 'owner-telegram-state.json').write_text(json.dumps(
            dict(questions={'parent': parent})))
        return key, owner, block, reference, parent

    def bridge_with_parent(self):
        state = self.root / 'state'
        config = self.root / 'telegram.env'
        config.write_text('TELEGRAM_BOT_TOKEN=FAKE_TOKEN\nTELEGRAM_CHAT_ID=123\n')
        config.chmod(0o600)
        transport = FakeTransport()
        bridge = owner_telegram.Bridge(state, self.root / 'ledger', self.root / 'chain',
                                       self.root / 'plan', config, transport=transport)
        state.chmod(0o700)
        question = 'أرسل المصدر المحدد؟'
        key = agreement_inputs.question_key('S1', question)
        question_id = hashlib.sha256(key.encode()).hexdigest()
        block = ('2026-11-25T00:00:00Z OWNER chat ' + key +
                 ' TELEGRAM update_id=1 message_id=70 from=123 raw_sha256=' + 'a' * 64 +
                 ' question_sha256=' + hashlib.sha256(question.encode()).hexdigest() +
                 ' Question: «' + question + '» Answer verbatim: «المصدر في الملف المحدد»')
        parent = dict(id=question_id, key=key, question=question,
                      question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                      status='answered', pending=dict(kind='text'),
                      receipt=dict(reference='ledger:2026-11-25T00:00:00Z#L1', line=1, block=block),
                      chat_id=123, message_id=70)
        bridge.save(dict(offset=0, questions={question_id: parent}))
        return bridge, transport, question_id, parent, block

    def cli(self, bridge, question_id, followup, *, host='khalidWorks', config=None):
        env = dict(os.environ, BALOOT_HOST=host, BALOOT_TEST_CLARIFICATION='1',
                   BALOOT_TEST_STATE=str(bridge.state), BALOOT_TEST_LEDGER=str(bridge.ledger),
                   BALOOT_TEST_CHAIN=str(bridge.chain), BALOOT_TEST_PLAN=str(bridge.plan),
                   BALOOT_TEST_CONFIG=str(config or bridge.config_path))
        args = ['bash', str(SUP / 'owner-ask.sh'), 'clarify', question_id, followup]
        return subprocess.run(args, env=env, capture_output=True, timeout=60)

    def assert_refusal_unchanged(self, bridge, question_id, followup, code):
        before = (bridge.state / 'owner-telegram-state.json').read_bytes()
        with patch('plan_owner.Owner.block', return_value=bridge.load()['questions'][question_id]['receipt']['block']):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, followup)
        self.assertEqual(str(caught.exception), code)
        self.assertEqual((bridge.state / 'owner-telegram-state.json').read_bytes(), before)

    def test_agent_cli_clarifies_already_answered_parent(self):
        bridge, _, question_id, parent, block = self.bridge_with_parent()
        env = dict(os.environ)
        env.pop('BALOOT_HOST', None)
        entry = SUP / 'owner-ask.sh'
        refused = subprocess.run(['bash', str(entry), 'clarify', question_id, 'ما المعيار المحدد؟'],
                                 env=env, capture_output=True, timeout=60)
        self.assertEqual(refused.returncode, 1)
        prior = dict(parent)
        with patch('plan_owner.Owner.block', return_value=block):
            binding = clarification.request(bridge, question_id, 'ما المعيار المحدد؟')
        saved = bridge.load()['questions'][question_id]
        self.assertEqual(saved['status'], 'answered')
        self.assertEqual(saved['receipt'], prior['receipt'])
        self.assertEqual(saved['question_sha256'], prior['question_sha256'])
        self.assertNotEqual(binding['child_key'], parent['key'])
        self.assertFalse(binding['audit_needed'])
        with patch('plan_owner.Owner.block', return_value=block):
            self.assertEqual(clarification.request(bridge, question_id, 'ما المعيار المحدد؟'), binding)
        audit = (bridge.state / 'owner-telegram.audit.jsonl').read_text()
        self.assertIn('clarification-requested', audit)
        self.assertNotIn('ما المعيار المحدد؟', audit)

    def test_request_refusal_codes_leave_parent_bytes_unchanged(self):
        cases = [
            ('clarification-text-line', 'سطر أول\nسطر ثان'),
            ('clarification-text-length', 'س' * 501),
            ('clarification-text-arabic', 'Please explain'),
        ]
        for code, followup in cases:
            with self.subTest(code=code):
                bridge, _, question_id, _, _ = self.bridge_with_parent()
                self.assert_refusal_unchanged(bridge, question_id, followup, code)
        for code, mutate in [
                ('clarification-parent-state', lambda row: row.update(status='sent')),
                ('clarification-parent-binding', lambda row: row.update(key='wrong')),
                ('clarification-parent-binding', lambda row: row.update(question_sha256='0' * 64)),
                ('clarification-parent-binding', lambda row: row['receipt'].update(block='wrong')),
                ('clarification-parent-binding', lambda row: row.update(pending=dict(kind='button')))]:
            with self.subTest(code=code, mutation=mutate):
                bridge, _, question_id, _, _ = self.bridge_with_parent()
                data = bridge.load()
                mutate(data['questions'][question_id])
                bridge.save(data)
                self.assert_refusal_unchanged(bridge, question_id, 'ما الدليل؟', code)

    def test_request_single_line_and_receipt_key_bindings(self):
        bridge, _, question_id, parent, block = self.bridge_with_parent()
        before = bridge.store.read_bytes()
        with patch.object(clarification, 'arabic_line', return_value=True), patch.object(
                owner_telegram, 'safe_fields'):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, 'سطر أول\nسطر ثان')
        self.assertEqual(str(caught.exception), 'clarification-text-line')
        self.assertEqual(bridge.store.read_bytes(), before)
        data = bridge.load()
        row = data['questions'][question_id]
        row['receipt']['block'] = block.replace('المصدر في الملف المحدد', 'إجابة أخرى')
        bridge.save(data)
        before = bridge.store.read_bytes()
        with patch('plan_owner.Owner.block', return_value=block):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(str(caught.exception), 'clarification-parent-binding')
        self.assertEqual(bridge.store.read_bytes(), before)
        data = bridge.load()
        row = data['questions'][question_id]
        original_key = parent['key']
        row['key'] = 'UNBOUND-KEY'
        altered_block = block.replace(original_key, 'UNBOUND-KEY')
        data['questions'][question_id]['receipt']['block'] = altered_block
        bridge.save(data)
        before = bridge.store.read_bytes()
        with patch('plan_owner.Owner.block', return_value=altered_block):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(str(caught.exception), 'clarification-parent-binding')
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_request_requires_bridge_auth_and_cli_host_gate(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        before = bridge.store.read_bytes()
        failed = self.cli(bridge, question_id, 'ما الدليل؟', config=self.root / 'missing.env')
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(bridge.store.read_bytes(), before)
        with patch.object(bridge, 'connect', side_effect=owner_telegram.Refused('config')):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(str(caught.exception), 'clarification-auth')
        self.assertEqual(bridge.store.read_bytes(), before)
        wrong_host = self.cli(bridge, question_id, 'ما الدليل؟', host='Suknana')
        self.assertEqual(wrong_host.returncode, 1)
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_cli_state_directory_symlink_and_mode_gates(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        before = bridge.store.read_bytes()
        real = self.root / 'real-state'
        real.mkdir(mode=0o700)
        symlink = self.root / 'linked-state'
        symlink.symlink_to(real)
        bridge.state = symlink
        refused = self.cli(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(bridge.store.read_bytes(), before)
        bridge.state = real
        real.chmod(0o755)
        refused = self.cli(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_cli_uid_and_landed_override_gates(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        before = bridge.store.read_bytes()
        args = ['clarify', question_id, 'ما الدليل؟', '--state', str(bridge.state),
                '--ledger', str(bridge.ledger), '--chain', str(bridge.chain),
                '--plan', str(bridge.plan), '--config', str(bridge.config_path)]
        with patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks', 'BALOOT_TEST_CLARIFICATION': '1'}):
            with patch.object(clarification.os, 'getuid', return_value=os.getuid() + 1):
                with patch('sys.stderr', io.StringIO()):
                    self.assertEqual(clarification.main(args), 1)
        self.assertEqual(bridge.store.read_bytes(), before)
        generation = self.root / 'generations' / 'g1' / 'baloot-autopilot3' / 'sup'
        module_dir = generation / 'owner_telegram_parts'
        module_dir.mkdir(parents=True)
        copied = module_dir / 'clarification.py'
        copied.write_bytes((SUP / 'owner_telegram_parts' / 'clarification.py').read_bytes())
        env = dict(os.environ, BALOOT_HOST='khalidWorks', BALOOT_TEST_CLARIFICATION='1',
                   BALOOT_TEST_STATE=str(bridge.state), BALOOT_TEST_LEDGER=str(bridge.ledger),
                   BALOOT_TEST_CHAIN=str(bridge.chain), BALOOT_TEST_PLAN=str(bridge.plan),
                   BALOOT_TEST_CONFIG=str(bridge.config_path), PYTHONPATH=str(SUP))
        result = subprocess.run([sys.executable, str(copied), *args], env=env,
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_nested_json_recursion_refuses_without_mutation(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        nested = b'[' * 2100 + b'0' + b']' * 2100
        bridge.store.write_bytes(nested)
        before = bridge.store.read_bytes()
        with self.assertRaises(owner_telegram.Refused) as caught:
            clarification.request(bridge, question_id, 'ما الدليل؟')
        self.assertEqual(str(caught.exception), 'clarification-state')
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_second_child_request_refuses_without_mutation(self):
        bridge, _, question_id, _, block = self.bridge_with_parent()
        with patch('plan_owner.Owner.block', return_value=block):
            clarification.request(bridge, question_id, 'ما الدليل؟')
        before = bridge.store.read_bytes()
        with patch('plan_owner.Owner.block', return_value=block):
            with self.assertRaises(owner_telegram.Refused) as caught:
                clarification.request(bridge, question_id, 'ما المعيار؟')
        self.assertEqual(str(caught.exception), 'clarification-already-requested')
        self.assertEqual(bridge.store.read_bytes(), before)

    def test_parent_answer_is_never_consumed_after_clarification(self):
        question = 'Need a measured source?'
        key, owner, block, reference, parent = self.clarified_parent(question)
        manifest = dict(open_questions=[question],
                        owner_instructions=[dict(source=reference, verbatim=block)])
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [question])
        self.assertEqual(result['owner_instructions'], [])

    def test_generate_and_refresh_keep_clarified_parent_open(self):
        question = 'Need a measured source?'
        key, owner, block, reference, _ = self.clarified_parent(question)
        tasks = self.root / 'tasks'
        tasks.mkdir()
        raw = json.dumps({'slices': [{'slice_id': 'S1'}]}).encode()
        plan_path = tasks / agreement_inputs.sources.V53_FILE
        plan_path.parent.mkdir(parents=True, exist_ok=True)
        plan_path.write_bytes(raw)
        row = dict(objective='Measure the current outcome', open_questions=[question])
        policy = ('## Scope Control\n- Change only EXPECTED_FILES.\n## Root-Cause Fixes\n'
                  'Preserve behavior.\n## Library-First Implementation\nUse admitted libraries.')

        def fake_git(repo, *args):
            if args[0] == 'rev-parse':
                return b'1' * 40
            if args[0] == 'ls-tree':
                return b'AGENTS.md\n'
            return policy.encode()

        with patch.object(agreement_inputs.sources, 'V53_SHA256', hashlib.sha256(raw).hexdigest()), patch.object(
                agreement_inputs, 'git', side_effect=fake_git), patch.object(
                agreement_inputs.sources, 'verified', side_effect=lambda data, digest: data), patch.object(
                agreement_inputs, 'source_context', return_value=(
                    {'slices': [{'slice_id': 'S1'}]}, row, owner, [], [], None)), patch(
                'agreement_producer_parts.input_context.publish', return_value='created'):
            generated = agreement_inputs.generate('S1', tasks=tasks, repo=self.root,
                                                   output_dir=self.root / 'generated', owner=owner)
        self.assertTrue(any(question in item for item in generated['open_questions']))
        primary = dict(source='tasks:' + agreement_inputs.sources.V53_FILE,
                       sha256=hashlib.sha256(raw).hexdigest())
        old = dict(owner_instructions=[dict(source=reference, verbatim=block)],
                   primary_evidence=[primary], scope_constraints=[], open_questions=[question])
        directory = self.root / 'refresh'
        directory.mkdir()
        (directory / 'S1.json').write_text(json.dumps(old))
        with patch.object(agreement_inputs.sources, 'V53_SHA256', hashlib.sha256(raw).hexdigest()), patch.object(
                agreement_inputs, 'git', side_effect=fake_git), patch.object(
                agreement_inputs.sources, 'verified', side_effect=lambda data, digest: data), patch.object(
                agreement_inputs, 'source_context', return_value=(
                    {'slices': [{'slice_id': 'S1'}]}, row, owner, [], [], None)):
            refreshed = agreement_inputs.refresh_inputs(
                'S1', tasks, self.root, None, directory, self.root, owner)
        self.assertTrue(any(question in item for item in refreshed['open_questions']))

    def test_plan_remedy_keeps_clarified_parent_open(self):
        question = 'Need a measured source?'
        _, owner, block, reference, _ = self.clarified_parent(question)
        root = self.root / 'pilot'
        state = self.root / 'state'
        evidence_dir = self.root / 'evidence'
        agreements = self.root / 'agreements'
        root.mkdir()
        state.mkdir()
        evidence_dir.mkdir()
        agreements.mkdir()
        packet = root / 'packet.json'
        packet.write_text('{}')
        evidence = dict(owner_instructions=[dict(source=reference, verbatim=block)],
                        primary_evidence=[], scope_constraints=[], open_questions=[question])
        (evidence_dir / 'S1.json').write_text(json.dumps(evidence))
        plan = {'slices': [dict(slice_id='S1', kind='PR', status='TODO')]}
        args = SimpleNamespace(root=root, repo=root, state=state, plan=root / 'plan.json',
                               completions=root / 'completions', ledger=root / 'ledger',
                               chain=root / 'chain', evidence_dir=evidence_dir, agreements=agreements,
                               base='1' * 40)
        pressure = 'agreement_producer_parts.remedy_pressure.recovery_capacity'
        with patch.object(plan_remedy, 'reservation', side_effect=lambda *args: nullcontext(1)), patch(
                'plan_overlays.load_effective', return_value=plan), patch(
                'plan_owner.Owner', return_value=owner), patch(
                'agreement_producer_parts.input_context.options', return_value={}), patch.object(
                plan_remedy, 'load_allowed', return_value=True), patch(
                pressure, return_value=True), patch.object(
                plan_remedy, 'packet_path', return_value=packet), patch.object(
                plan_remedy, 'effective_expected_files', return_value={'error': None}), patch.object(
                plan_remedy, 'agreement_tooling', return_value=None), patch.object(
                plan_remedy, 'log'), patch.object(plan_remedy, 'run_child', return_value=0):
            rc = plan_remedy.tick(dict(result='PACKET_REQUEST', packet_requests=[
                dict(slice_id='S1', request='AGREEMENT')]), args)
        self.assertEqual(rc, 0)
        refreshed = json.loads((evidence_dir / 'S1.json').read_text())
        self.assertEqual(refreshed['open_questions'], [question])
        self.assertEqual(refreshed['owner_instructions'], [])

    def test_substantive_parent_answer_still_consumes(self):
        question = 'Need a measured source?'
        key = agreement_inputs.question_key('S1', question)
        owner, block, reference = self.owner_answer(key, question, 'the measured source', 1)
        result = agreement_inputs.answered_inputs('S1', dict(
            open_questions=[question], owner_instructions=[]), owner)
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source=reference, verbatim=block)])

    def test_child_answer_binds_to_parent_and_is_consumed(self):
        question = 'Need a measured source?'
        key = agreement_inputs.question_key('S1', question)
        child_question = clarification.child_question(dict(question=question), 'ما النتيجة؟')
        child_key = 'clarification-child-key'
        parent_reference = 'ledger:2026-11-24T00:00:00Z#L1'
        owner, block, child_reference = self.owner_answer(child_key, child_question, 'النتيجة 42', 2)
        binding = dict(parent_id='parent-id', parent_key=key, parent_question=question,
                       parent_question_sha256=hashlib.sha256(question.encode()).hexdigest(),
                       parent_receipt=parent_reference, child_key=child_key,
                       child_question=child_question,
                       child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest(),
                       child_delivery='sent')
        parent = dict(id='parent-id', key=key, question=question, status='answered',
                      receipt=dict(reference=parent_reference), clarification=binding)
        child = dict(id='child-id', key=child_key, question=child_question, status='answered',
                     receipt=dict(reference=child_reference), clarification_parent=dict(
                         parent_id='wrong-parent', parent_key=key, parent_receipt=parent_reference,
                         parent_question_sha256=binding['parent_question_sha256'],
                         child_key=child_key,
                         child_question_sha256=binding['child_question_sha256']))
        path = self.root / 'owner-telegram-state.json'
        path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        manifest = dict(open_questions=[question], owner_instructions=[])
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [question])
        self.assertEqual(result['owner_instructions'], [])
        child['clarification_parent']['parent_id'] = 'parent-id'
        path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [])
        self.assertEqual(result['owner_instructions'], [dict(source=child_reference, verbatim=block)])
        for delivery, status in (('pending', 'answered'), ('sent', 'sending')):
            binding['child_delivery'] = delivery
            child['status'] = status
            path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
            result = agreement_inputs.answered_inputs('S1', manifest, owner)
            self.assertEqual(result['open_questions'], [question])
        binding['child_delivery'] = 'sent'
        child['status'] = 'answered'
        owner, block, child_reference = self.owner_answer(child_key, child_question, 'No Arabic', 2)
        child['receipt'] = dict(reference=child_reference)
        path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [question])
        self.assertEqual(result['owner_instructions'], [])

    def test_clarified_parent_reply_refuses_and_routing_retries_are_safe(self):
        bridge, transport, question_id, parent, _ = self.bridge_with_parent()
        bridge.connect()
        data = bridge.load()
        row = data['questions'][question_id]
        row['clarification'] = dict(child_key='child', child_delivery='sent')
        update = {'message': {'from': dict(id=123), 'chat': dict(id=123),
                  'message_id': 72, 'text': 'جواب', 'reply_to_message': dict(
                      message_id=70, chat=dict(id=123), text=parent['question'])}}
        with self.assertRaises(owner_telegram.Refused) as caught:
            bridge.typed_reply(data, update)
        self.assertEqual(str(caught.exception), 'already-answered')
        self.assertEqual(bridge.ask(parent['key'], parent['question'])['status'], 'answered')
        bridge.run_operation('questions', question_id)
        self.assertEqual(bridge.load()['questions'][question_id]['status'], 'answered')

    def test_child_dispatch_order_lock_and_recovery(self):
        bridge, transport, question_id, _, block = self.bridge_with_parent()
        with patch('plan_owner.Owner.block', return_value=block), patch.object(
                bridge, 'audit', side_effect=OSError('fixture audit outage')):
            binding = clarification.request(bridge, question_id, 'ما المصدر؟')
        self.assertTrue(binding['audit_needed'])
        original_ask = bridge.ask

        def checked_ask(key, question, **kwargs):
            audit = (bridge.state / 'owner-telegram.audit.jsonl').read_text()
            self.assertIn('clarification-requested', audit)
            self.assertIsNone(getattr(bridge.operation, 'target', None))
            return original_ask(key, question, **kwargs)

        bridge.ask = checked_ask
        original_lock = owner_telegram.locked

        def guarded_lock(path):
            if Path(path).name == '.owner-telegram.lock':
                self.assertIsNone(getattr(bridge.operation, 'target', None))
            return original_lock(path)

        with patch.object(bridge, 'backfill_continuations'), patch.object(
                bridge, 'ask_stopped_continuations'), patch.object(
                owner_telegram, 'locked', side_effect=guarded_lock):
            bridge.poll_once(wait=False)
        data = bridge.load()
        parent = data['questions'][question_id]
        rendered = parent['clarification']['child_question']
        self.assertEqual(parent['clarification']['child_delivery'], 'sent')
        self.assertFalse(parent['clarification']['audit_needed'])
        self.assertEqual(len([call for call in transport.calls if call[0] == 'sendMessage' and
                              call[1].get('text') == rendered]), 1)
        self.assertIsNone(getattr(bridge.operation, 'target', None))
        audit_before = (bridge.state / 'owner-telegram.audit.jsonl').read_text()
        sent_before = len([call for call in transport.calls if call[0] == 'sendMessage'])
        with patch.object(bridge, 'backfill_continuations'), patch.object(
                bridge, 'ask_stopped_continuations'):
            bridge.poll_once(wait=False)
        self.assertEqual(len([call for call in transport.calls if call[0] == 'sendMessage']), sent_before)
        self.assertEqual((bridge.state / 'owner-telegram.audit.jsonl').read_text(), audit_before)
        transport.updates.append(dict(update_id=2, message=dict(
            from_=dict(id=123), chat=dict(id=123), message_id=72, text='الإجابة المحددة',
            reply_to_message=dict(message_id=71, chat=dict(id=123), text=rendered))))
        transport.updates[-1]['message']['from'] = transport.updates[-1]['message'].pop('from_')
        with patch.object(bridge, 'backfill_continuations'), patch.object(
                bridge, 'dispatch_operations'), patch.object(bridge, 'ask_stopped_continuations'):
            bridge.poll_once(wait=False)
        child = bridge.load()['questions'][hashlib.sha256(
            bridge.load()['questions'][question_id]['clarification']['child_key'].encode()).hexdigest()]
        self.assertEqual(child['status'], 'recording')
        self.assertEqual(child['pending']['answer'], 'الإجابة المحددة')

    def test_sending_child_becomes_one_uncertain_hold(self):
        bridge, transport, question_id, _, block = self.bridge_with_parent()
        with patch('plan_owner.Owner.block', return_value=block):
            clarification.request(bridge, question_id, 'ما المصدر؟')
        data = bridge.load()
        binding = data['questions'][question_id]['clarification']
        child_id = hashlib.sha256(binding['child_key'].encode()).hexdigest()
        data['questions'][child_id] = dict(
            id=child_id,
            key=binding['child_key'], question=binding['child_question'], status='sending')
        bridge.save(data)
        bridge.poll_once(wait=False)
        self.assertEqual(bridge.load()['questions'][question_id]['clarification']['child_delivery'], 'uncertain')
        audit_path = bridge.state / 'owner-telegram.audit.jsonl'
        first = audit_path.read_text().count('clarification-child-uncertain')
        calls = len([call for call in transport.calls if call[0] == 'sendMessage'])
        bridge.poll_once(wait=False)
        self.assertEqual(len([call for call in transport.calls if call[0] == 'sendMessage']), calls)
        self.assertEqual(audit_path.read_text().count('clarification-child-uncertain'), first)

    def test_child_correction_offer_and_single_use(self):
        from owner_telegram_parts import correction
        bridge, transport, question_id, parent, _ = self.bridge_with_parent()
        bridge.chat = 123
        child_question = clarification.child_question(parent, 'ما معيار النجاح؟')
        child_key = 'child-key'
        binding = dict(parent_id=question_id, parent_question_sha256=parent['question_sha256'],
                       child_key=child_key, child_question=child_question,
                       child_question_sha256=hashlib.sha256(child_question.encode()).hexdigest())
        data = bridge.load()
        stored_parent = data['questions'][question_id]
        stored_parent['clarification'] = dict(binding, child_delivery='sent')
        bridge.save(data)
        q = dict(id='child-id', key=child_key, question=child_question,
                 question_sha256=binding['child_question_sha256'], status='answered',
                 pending=dict(kind='text', answer='No usable Arabic evidence'),
                 receipt=dict(reference='ledger:2026-11-25T00:00:00Z#L2'),
                 clarification_parent=binding, message_id=71, chat_id=123)
        self.assertTrue(correction.recovery_eligible(bridge, q))
        self.assertTrue(correction.unusable(bridge, q))
        data = bridge.load()
        data['questions'][question_id]['clarification'] = dict(
            parent_id=question_id, parent_key=parent['key'],
            parent_question_sha256=parent['question_sha256'], parent_receipt=parent['receipt']['reference'],
            child_key=child_key, child_question=child_question,
            child_question_sha256=binding['child_question_sha256'], child_delivery='sent')
        data['questions']['child-id'] = q
        q.update(receipt=dict(reference='ledger:2026-11-25T00:00:00Z#L2', line=2),
                 pending=dict(kind='text', answer='No usable Arabic evidence', update_id=2),
                 message_id=71, chat_id=123)
        bridge.connect()
        bridge.notify(data, q)
        correction_displayed = next(call[1]['text'] for call in transport.calls
                                    if call[0] == 'editMessageText')
        self.assertIn(correction.INSTRUCTION, correction_displayed)
        reply = dict(message_id=71, chat=dict(id=123), text=correction_displayed)
        update = {'message': {'from': dict(id=123), 'chat': dict(id=123), 'message_id': 72,
                  'text': 'الإجابة المصححة', 'reply_to_message': reply}}
        with bridge._owner_api.locked(bridge.state / '.owner-telegram.lock'):
            data = bridge.load()
        q = data['questions']['child-id']
        self.assertEqual(bridge.typed_reply(data, update)[1]['answer'], 'الإجابة المصححة')
        with self.assertRaises(owner_telegram.Refused) as caught:
            bridge.typed_reply(data, update)
        self.assertEqual(str(caught.exception), 'already-answered')
        usable_data = bridge.load()
        usable = usable_data['questions']['child-id']
        usable['pending']['answer'] = 'إجابة صالحة بالعربية'
        usable.pop('correction_binding', None)
        usable.pop('notified_text_sha256', None)
        bridge.notify(usable_data, usable)
        displayed = [call[1]['text'] for call in transport.calls if call[0] == 'editMessageText'][-1]
        self.assertNotIn(correction.INSTRUCTION, displayed)
        self.assertFalse(correction.unusable(bridge, usable))
        parent_question = 'LR119-F0: [missing-primary-source] x'
        parent_row = dict(question=parent_question,
                          key=agreement_inputs.question_key('LR119-F0', parent_question),
                          status='answered', pending=dict(kind='text'), receipt=dict(reference='receipt'),
                          clarification={})
        self.assertFalse(correction.target(parent_row) or correction.recovery_eligible(bridge, parent_row))

    def test_existing_keyboard_and_no_markup_contracts(self):
        from owner_telegram import callback_answers
        question = 'سؤال توضيح للسؤال الأصلي “Q”: ما الدليل؟ أجب عن سؤال التوضيح في سطر واحد.'
        self.assertEqual(callback_answers(question), {})

    def test_agent_followup_template_arabic_bounds_and_canonical_bytes(self):
        exact = 'A' * 1400
        full = clarification.child_question(dict(question=exact), 'ما المصدر؟')
        self.assertIn('“' + exact + '”', full)
        original = 'A' * 1401
        rendered = clarification.child_question(dict(question=original), 'ما المصدر؟')
        self.assertTrue(rendered.startswith('سؤال توضيح للسؤال الأصلي “' + original[:1400] + '…”'))
        supplementary = '😀' * 1401
        mixed = clarification.child_question(dict(question=supplementary), 'ما المصدر؟')
        self.assertIn('😀' * 1400 + '…', mixed)
        self.assertLessEqual(len(mixed.encode('utf-16-le')) // 2, 3900)
        self.assertTrue(clarification.arabic_line('ما المصدر؟'))
        self.assertFalse(clarification.arabic_line('No Arabic'))


if __name__ == '__main__':
    unittest.main()
