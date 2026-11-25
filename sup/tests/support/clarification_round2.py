"""Focused round-two clarification concurrency, refresh, and CLI gate regressions."""
# LIBRARY_ADMISSION: fixtures | json/hashlib/pathlib 3.12 | loads/dumps; sha256; Path | docs 2026-11-25 | this test
# LIBRARY_ADMISSION: mocks | unittest.mock 3.12 | patch; redirect_stderr | docs 2026-11-25 | this test
import hashlib
import io
import json
import os
import stat
from types import SimpleNamespace
from contextlib import redirect_stderr
from unittest.mock import patch
import agreement_inputs
import owner_telegram
from owner_telegram_parts import clarification
class ModuleProxy:

    def __init__(self, module, **overrides):
        self.module = module
        self.overrides = overrides

    def __getattr__(self, name):
        return self.overrides.get(name, getattr(self.module, name))

class ClarificationRound2Methods:
    def _main_args(self, bridge, question_id):
        return ['clarify', question_id, 'ما الدليل؟', '--state', str(bridge.state),
                '--ledger', str(bridge.ledger), '--chain', str(bridge.chain),
                '--plan', str(bridge.plan), '--config', str(bridge.config_path)]

    def _run_main(self, bridge, question_id, *, host='khalidWorks', test_override='1', block=None):
        if block is None:
            block = bridge.load()['questions'][question_id]['receipt']['block']
        env = dict(BALOOT_HOST=host, BALOOT_TEST_CLARIFICATION=test_override)
        stderr = io.StringIO()
        with patch.dict(os.environ, env, clear=False), redirect_stderr(stderr), patch(
                'plan_owner.Owner.block', return_value=block), patch.object(
                owner_telegram, 'Transport', return_value=lambda method, payload: []):
            result = clarification.main(self._main_args(bridge, question_id))
        return result, stderr.getvalue()

    def _assert_cli_refusal(self, bridge, question_id, **kwargs):
        result, stderr = self._run_main(bridge, question_id, **kwargs)
        self.assertEqual((result, stderr), (1, 'owner clarification refused\n'))

    def test_stale_worker_save_preserves_new_clarification_binding(self):
        bridge, _, question_id, _, block = self.bridge_with_parent()
        stale = bridge.load()
        with patch('plan_owner.Owner.block', return_value=block):
            clarification.request(bridge, question_id, 'ما الدليل؟')
        bridge.operation = SimpleNamespace(target=('questions', question_id))
        stale['questions'][question_id]['notification_pending'] = False
        bridge.save(stale)
        saved = bridge.load()['questions'][question_id]
        self.assertFalse(saved['notification_pending'])
        self.assertEqual(saved['clarification']['child_question'],
                         clarification.child_question(saved, 'ما الدليل؟'))
        bridge.operation = None
        latest = bridge.load()
        latest['questions']['child'] = {}
        bridge.save(latest)
        stale = bridge.load()
        latest['questions']['child']['clarification_parent'] = {'parent_id': 'parent'}
        bridge.save(latest)
        bridge.operation = SimpleNamespace(target=('questions', 'child'))
        bridge.save(stale)
        self.assertEqual(bridge.load()['questions']['child']['clarification_parent'], {'parent_id': 'parent'})

    def test_refresh_keeps_non_arabic_clarification_answer_open(self):
        question = 'Need a measured source?'
        key, _, _, parent_reference, parent = self.clarified_parent(question)
        binding = parent['clarification']
        binding['child_delivery'] = 'sent'
        owner, block, child_reference = self.owner_answer(
            binding['child_key'], binding['child_question'], 'No Arabic', 2)
        child = dict(id='child-id', key=binding['child_key'], question=binding['child_question'],
                     status='answered', receipt=dict(reference=child_reference),
                     clarification_parent=dict(parent_id=parent['id'], parent_key=key,
                         parent_receipt=parent_reference,
                         parent_question_sha256=binding['parent_question_sha256'],
                         child_key=binding['child_key'],
                         child_question_sha256=binding['child_question_sha256']))
        state_path = self.root / 'owner-telegram-state.json'
        state_path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        owner.state = self.root
        tasks = self.root / 'tasks'
        tasks.mkdir()
        raw = b'{"slices": [{"slice_id": "S1"}]}'
        (tasks / agreement_inputs.sources.V53_FILE).write_bytes(raw)
        directory = self.root / 'refresh'
        directory.mkdir()
        old = dict(owner_instructions=[dict(source=agreement_inputs.APPROVAL, verbatim='approval')],
                   primary_evidence=[], scope_constraints=[], open_questions=[question])
        (directory / 'S1.json').write_text(json.dumps(old))
        fresh = dict(owner_instructions=[], primary_evidence=[], scope_constraints=[],
                     open_questions=[question])
        def fake_git(repo, *args):
            return b'1' * 40
        with patch.object(agreement_inputs.sources, 'V53_SHA256', hashlib.sha256(raw).hexdigest()), patch.object(
                agreement_inputs, 'git', side_effect=fake_git), patch.object(
                agreement_inputs.sources, 'verified', side_effect=lambda data, digest: data), patch.object(
                agreement_inputs, 'source_context', return_value=(
                    {'slices': [{'slice_id': 'S1'}]}, {'objective': 'Measure the result'},
                    owner, [], [], None)), patch.object(
                agreement_inputs, 'manifest', return_value=fresh), patch.object(
                agreement_inputs.sources, 'validate_row', return_value=True):
            refreshed = agreement_inputs.refresh_inputs(
                'S1', tasks, self.root, None, directory, self.root, owner)
        self.assertEqual(refreshed['open_questions'], [question])
        self.assertNotIn(block, (directory / 'S1.json').read_text())

    def test_cli_positive_control_with_valid_store_and_stub_transport(self):
        bridge, _, question_id, _, block = self.bridge_with_parent()
        with patch('plan_owner.Owner.block', return_value=block):
            result, stderr = self._run_main(bridge, question_id)
        self.assertEqual(result, 0)
        self.assertEqual(stderr, '')
        self.assertIn('clarification', bridge.load()['questions'][question_id])

    def test_cli_host_gate_refuses_with_valid_store_and_transport(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        self._assert_cli_refusal(bridge, question_id, host='sknana')

    def test_cli_override_requires_test_environment_gate(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        stderr = io.StringIO()
        block = bridge.load()['questions'][question_id]['receipt']['block']
        with patch.dict(os.environ, {'BALOOT_HOST': 'khalidWorks'}, clear=False), redirect_stderr(stderr), patch(
                'plan_owner.Owner.block', return_value=block), patch.object(
                owner_telegram, 'Transport', return_value=lambda method, payload: []):
            os.environ.pop('BALOOT_TEST_CLARIFICATION', None)
            with self.assertRaises(SystemExit) as caught:
                clarification.main(self._main_args(bridge, question_id))
        self.assertEqual(caught.exception.code, 2)
        self.assertEqual(stderr.getvalue(), '')

    def test_cli_state_directory_type_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        fake_stat = ModuleProxy(stat, S_ISDIR=lambda mode: False)
        with patch.object(clarification, 'stat', fake_stat):
            self._assert_cli_refusal(bridge, question_id)
        linked = self.root / 'linked-state'
        linked.symlink_to(bridge.state)
        bridge.state = linked
        self._assert_cli_refusal(bridge, question_id)

    def test_cli_state_directory_uid_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        path_type = type(bridge.state)
        real_lstat = path_type.lstat
        def changed_lstat(path):
            result = real_lstat(path)
            if path == bridge.state:
                return SimpleNamespace(st_mode=result.st_mode, st_uid=result.st_uid + 1)
            return result
        with patch.object(path_type, 'lstat', changed_lstat):
            self._assert_cli_refusal(bridge, question_id)

    def test_cli_state_directory_mode_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        fake_stat = ModuleProxy(
            stat, S_IMODE=lambda mode: 0o755 if stat.S_IMODE(mode) == 0o700 else 0o600)
        with patch.object(clarification, 'stat', fake_stat):
            self._assert_cli_refusal(bridge, question_id)

    def test_cli_store_symlink_gate_refuses_with_valid_target(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        block = bridge.load()['questions'][question_id]['receipt']['block']
        raw = bridge.store.read_bytes()
        bridge.store.unlink()
        target = self.root / 'valid-store.json'
        target.write_bytes(raw)
        bridge.store.symlink_to(target)
        fake_stat = ModuleProxy(
            stat, S_ISREG=lambda mode: True,
            S_IMODE=lambda mode: 0o600 if stat.S_ISLNK(mode) else stat.S_IMODE(mode))
        with patch.object(clarification, 'stat', fake_stat), patch.object(
                owner_telegram.Bridge, 'load', lambda instance: json.loads(instance.store.read_bytes())), patch.object(
                owner_telegram, 'atomic', lambda path, raw: path.resolve().write_bytes(raw)):
            self._assert_cli_refusal(bridge, question_id, block=block)

    def test_cli_store_mode_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        bridge.store.chmod(0o644)
        self._assert_cli_refusal(bridge, question_id)

    def test_cli_store_uid_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        bridge.store.chmod(0o600)
        store = bridge.store
        path_type = type(store)
        real_lstat = path_type.lstat

        def changed_lstat(path):
            result = real_lstat(path)
            return SimpleNamespace(st_mode=result.st_mode, st_uid=result.st_uid + 1) if path == store else result

        with patch.object(path_type, 'lstat', changed_lstat):
            self._assert_cli_refusal(bridge, question_id)

    def test_cli_store_regular_file_gate_refuses_with_valid_store(self):
        bridge, _, question_id, _, _ = self.bridge_with_parent()
        with patch.object(clarification, 'stat', ModuleProxy(stat, S_ISREG=lambda mode: False)):
            self._assert_cli_refusal(bridge, question_id)

    def _child_consumer_fixture(self, question):
        key, _, _, parent_reference, parent = self.clarified_parent(question)
        binding = parent['clarification']
        binding['child_delivery'] = 'sent'
        owner, block, child_reference = self.owner_answer(
            binding['child_key'], binding['child_question'], 'النتيجة 42', 2)
        child = dict(id='child-id', key=binding['child_key'], question=binding['child_question'],
                     status='answered',
                     receipt=dict(reference=child_reference), clarification_parent=dict(
                         parent_id='parent-id', parent_key=key, parent_receipt=parent_reference,
                         parent_question_sha256=binding['parent_question_sha256'],
                         child_key=binding['child_key'],
                         child_question_sha256=binding['child_question_sha256']))
        path = self.root / 'owner-telegram-state.json'
        path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        return owner, path, parent, child, dict(open_questions=[question], owner_instructions=[])

    def _assert_child_binding_mutation_stays_open(self, field, value):
        question = 'Need a measured source?'
        owner, path, parent, child, manifest = self._child_consumer_fixture(question)
        parent['clarification'][field] = value
        if field == 'child_question':
            child['question'] = value
        path.write_text(json.dumps(dict(questions={'parent': parent, 'child': child})))
        result = agreement_inputs.answered_inputs('S1', manifest, owner)
        self.assertEqual(result['open_questions'], [question])
        self.assertEqual(result['owner_instructions'], [])

    def test_child_question_and_parent_identity_bindings_are_required(self):
        for field, value in (('child_question', None), ('parent_key', 'wrong-parent-key'),
                             ('parent_id', 'wrong-parent-id')):
            with self.subTest(field=field):
                self._assert_child_binding_mutation_stays_open(field, value)
