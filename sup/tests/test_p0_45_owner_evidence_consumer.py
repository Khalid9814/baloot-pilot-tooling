"""Verified worker rows require a complete, bound owner evidence generation."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests.support.p044_owner_evidence import prepare_owner_evidence


class WorkerEvidenceConsumerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.tasks = self.root / 'tasks'
        self.fixture = prepare_owner_evidence(self.tasks, self.state)
        (self.state / 'fix-round-limit').write_bytes(b'8\n')
        import decision_inventory
        files = decision_inventory.snapshot(self.state)['files']
        evidence = {
            'ledger_b64': base64.b64encode(self.fixture['ledger'].read_bytes()).decode(),
            'chain_b64': base64.b64encode(self.fixture['chain'].read_bytes()).decode(),
            'checkpoint_b64': base64.b64encode(self.fixture['checkpoint'].read_bytes()).decode(),
            'telegram_receipts': {
                uid: base64.b64encode(path.read_bytes()).decode()
                for uid, path in self.fixture['receipts'].items()},
        }
        evidence['generation'] = self._digest(evidence)
        self.inventory = {
            'version': 1,
            'generation': decision_inventory.snapshot_digest(files),
            'files': files,
        }
        self.evidence = evidence
        self.state.joinpath('decision-inventory.json').write_bytes(self._json(self.inventory))
        self.state.joinpath('decision-owner-evidence.json').write_bytes(self._json(evidence))
        self.binding = {
            'inventory_sha256': hashlib.sha256(
                (self.state / 'decision-inventory.json').read_bytes()).hexdigest(),
            'evidence_sha256': hashlib.sha256(
                (self.state / 'decision-owner-evidence.json').read_bytes()).hexdigest(),
        }
        self.state.joinpath('decision-owner-evidence.binding.json').write_bytes(
            self._json(self.binding))
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'consumer_chain', SUP / 'owner-ledger-chain.py')
        self.chain = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.chain)
        self.rows = self.chain.decode(self.fixture['chain'].read_text())
        from owner_channel import MARKER
        self.block = next(json.loads(row[4]) for row in self.rows if MARKER.search(row[4]))
        self.span = next(row[1] for row in self.rows if json.loads(row[4]) == self.block)

    @staticmethod
    def _json(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()

    @staticmethod
    def _digest(value):
        return hashlib.sha256(json.dumps(
            value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()

    def worker_rows(self):
        rows = [list(row) for row in self.rows]
        for row in rows:
            if row[1] == self.span and json.loads(row[4]) == self.block:
                row.append('worker')
                break
        return rows

    def publish_evidence(self, evidence, inventory=None):
        if inventory is None:
            inventory = self.inventory
        sidecar = self._json(evidence)
        inventory_raw = self._json(inventory)
        (self.state / 'decision-owner-evidence.json').write_bytes(sidecar)
        (self.state / 'decision-inventory.json').write_bytes(inventory_raw)
        binding = {
            'inventory_sha256': hashlib.sha256(inventory_raw).hexdigest(),
            'evidence_sha256': hashlib.sha256(sidecar).hexdigest(),
        }
        (self.state / 'decision-owner-evidence.binding.json').write_bytes(
            self._json(binding))

    def test_deleted_worker_evidence_refuses(self):
        import owner_channel
        (self.state / 'decision-owner-evidence.json').unlink()
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_provider_origin_controls_mode_without_disk_probe(self):
        import owner_channel
        paths = {path.name: path.read_bytes() for path in self.state.iterdir() if path.is_file()}
        paths['owner-telegram/' + self.fixture['receipt'].name] = self.fixture['archive']
        seen = set()
        for path in self.state.iterdir():
            if path.is_file():
                path.unlink()

        def provider(path, missing=None):
            key = path.name if path.parent == self.state else path.parent.name + '/' + path.name
            seen.add(key)
            return paths.get(key, missing)

        owner_channel.require(self.block, self.worker_rows(), state=self.state,
                              read_file=provider)
        self.assertTrue({
            'decision-inventory.json', 'decision-owner-evidence.json',
            'decision-owner-evidence.binding.json'}.issubset(seen))

    def test_provider_nonbytes_missing_fallback_refuses(self):
        import owner_channel
        import decision_inventory
        record = {
            'version': 1,
            'generation': self.inventory['generation'],
            'files': self.inventory['files'],
            'owner_evidence': self.evidence,
        }

        def provider(_path, missing=None):
            return {} if missing == b'' else missing

        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  read_file=provider, selected_span=self.span)
        with self.assertRaisesRegex(ValueError, '^worker evidence publication missing$'):
            decision_inventory.read_worker_evidence(self.state, record,
                                                    read_file=provider)

    def test_central_receipt_input_set_unchanged(self):
        import owner_channel
        rows = [list(row) for row in self.rows]
        selected = next(row for row in rows if row[1] == self.span)
        selected.append('central')
        mode = self.state / 'owner-approval-mode'
        mode.write_bytes(b'both\n')
        receipt = self.fixture['receipt']
        inputs = {}

        def provider(path, missing=None):
            inputs[str(path)] = missing
            if path == mode:
                return b'both\n'
            if path == receipt:
                return self.fixture['archive']
            if path.name == 'owner-telegram-state.json':
                return b''
            raise AssertionError('unexpected central provider read: ' + str(path))

        owner_channel.require(self.block, rows, state=self.state, read_file=provider,
                              selected_span=self.span)
        self.assertEqual(set(inputs), {
            str(mode), str(receipt), str(self.state / 'owner-telegram-state.json')})

    def test_missing_worker_evidence_replays_live_refusal(self):
        import owner_channel
        observed = []

        def provider(path, missing=None):
            observed.append((str(path), missing))
            if path.name == 'owner-approval-mode':
                return b'both\n'
            if path.name == 'owner-telegram':
                return self.fixture['archive']
            return missing

        outcomes = []
        for _ in range(2):
            with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$') as caught:
                owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                      read_file=provider, selected_span=self.span)
            outcomes.append((type(caught.exception), str(caught.exception)))
        evidence_reads = [entry for entry in observed if entry[0].endswith(
            ('decision-inventory.json', 'decision-owner-evidence.json',
             'decision-owner-evidence.binding.json'))]
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(len(evidence_reads), 6)
        self.assertTrue(all(missing == b'' for _, missing in evidence_reads))

    def test_audit_replay_equals_live_for_central_and_worker(self):
        import owner_channel
        self.fixture['receipt'].chmod(0o600)
        mode = self.state / 'owner-approval-mode'
        mode.write_bytes(b'both\n')
        central_inputs = {
            str(mode): b'both\n',
            str(self.fixture['receipt']): self.fixture['archive'],
            str(self.state / 'owner-telegram-state.json'): b'',
        }
        central_reads = {}

        def central_provider(path, missing=None):
            value = central_inputs.get(str(path), missing)
            central_reads[str(path)] = value
            return value

        central_live = owner_channel.require(self.block, self.rows, state=self.state,
                                             selected_span=self.span)
        central_replay = owner_channel.require(
            self.block, self.rows, state=self.state, read_file=central_provider,
            selected_span=self.span)
        self.assertIsNone(central_live)
        self.assertIsNone(central_replay)
        self.assertEqual(set(central_reads), set(central_inputs))

        rows = self.worker_rows()
        paths = {path.name: path.read_bytes() for path in self.state.iterdir() if path.is_file()}
        paths['owner-telegram/' + self.fixture['receipt'].name] = self.fixture['archive']
        live = owner_channel.require(self.block, rows, state=self.state,
                                     selected_span=self.span)
        replay_inputs = {}

        def replay_provider(path, missing=None):
            key = path.name if path.parent == self.state else path.parent.name + '/' + path.name
            value = paths.get(key, missing)
            replay_inputs[str(path)] = value
            return value

        replay = owner_channel.require(self.block, rows, state=self.state,
                                       read_file=replay_provider, selected_span=self.span)
        self.assertIsNone(live)
        self.assertIsNone(replay)
        self.assertEqual({
            Path(key).name for key in replay_inputs
        } & {'decision-inventory.json', 'decision-owner-evidence.json',
             'decision-owner-evidence.binding.json'},
            {'decision-inventory.json', 'decision-owner-evidence.json',
             'decision-owner-evidence.binding.json'})

    def test_binding_digest_and_shape_are_strict(self):
        import owner_channel
        path = self.state / 'decision-owner-evidence.binding.json'
        path.write_bytes(self._json(dict(self.binding, extra='reject')))
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_binding_digest_mismatch_refuses(self):
        import owner_channel
        self.binding['inventory_sha256'] = '0' * 64
        (self.state / 'decision-owner-evidence.binding.json').write_bytes(
            self._json(self.binding))
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_binding_duplicate_keys_refuse(self):
        import owner_channel
        inventory_digest = self.binding['inventory_sha256']
        evidence_digest = self.binding['evidence_sha256']
        raw = ('{"inventory_sha256":"' + inventory_digest +
               '","inventory_sha256":"' + inventory_digest +
               '","evidence_sha256":"' + evidence_digest + '"}').encode()
        (self.state / 'decision-owner-evidence.binding.json').write_bytes(raw)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_binding_symlink_refuses(self):
        import owner_channel
        self.fixture['receipt'].chmod(0o600)
        path = self.state / 'decision-owner-evidence.binding.json'
        target = self.root / 'binding-target.json'
        target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)
        with mock.patch.object(owner_channel, 'read', side_effect=lambda item: item.read_bytes()):
            with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
                owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                      selected_span=self.span)

    def test_evidence_generation_mismatch_refuses(self):
        import owner_channel
        evidence = dict(self.evidence, generation='0' * 64)
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_envelope_rejects_additional_properties(self):
        import decision_inventory
        record = {
            'version': 1,
            'generation': self.inventory['generation'],
            'files': self.inventory['files'],
            'owner_evidence': self.evidence,
            'unexpected': True,
        }
        with self.assertRaisesRegex(ValueError, '^worker evidence schema invalid$'):
            decision_inventory.read_worker_evidence(self.state, record)

    def test_inventory_digest_mismatch_refuses(self):
        import decision_inventory
        record = {
            'version': 1,
            'generation': '0' * 64,
            'files': self.inventory['files'],
            'owner_evidence': self.evidence,
        }
        inventory = dict(self.inventory, generation=record['generation'])
        self.publish_evidence(self.evidence, inventory)
        with self.assertRaisesRegex(ValueError, '^worker decision inventory invalid$'):
            decision_inventory.read_worker_evidence(self.state, record)

    def test_noncanonical_base64_refuses(self):
        import decision_inventory
        inventory = dict(self.inventory)
        inventory['files'] = dict(self.inventory['files'])
        name = next(iter(inventory['files']))
        raw = b'f'
        canonical = base64.b64encode(raw).decode()
        inventory['files'][name] = canonical[:-3] + 'h=='
        inventory['generation'] = decision_inventory.snapshot_digest(inventory['files'])
        (self.state / name).write_bytes(raw)
        self.publish_evidence(self.evidence, inventory)
        record = {
            'version': 1,
            'generation': inventory['generation'],
            'files': inventory['files'],
            'owner_evidence': self.evidence,
        }
        with self.assertRaisesRegex(ValueError, '^worker evidence base64 invalid$'):
            decision_inventory.read_worker_evidence(self.state, record)

    def test_evidence_generation_and_receipt_digest_are_checked(self):
        import owner_channel
        evidence = dict(self.evidence)
        evidence['telegram_receipts'] = dict(evidence['telegram_receipts'])
        evidence['telegram_receipts'][self.fixture['update_id']] = base64.b64encode(b'{}').decode()
        evidence['generation'] = self._digest({key: value for key, value in evidence.items()
                                                if key != 'generation'})
        self.fixture['receipt'].write_bytes(b'{}')
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_owner_verify_rejects_checkpoint_head_outside_chain(self):
        import owner_channel
        evidence = dict(self.evidence)
        checkpoint = json.loads(base64.b64decode(evidence['checkpoint_b64']))
        checkpoint['head'] = '0' * 64
        evidence['checkpoint_b64'] = base64.b64encode(self._json(checkpoint)).decode()
        evidence['generation'] = self._digest({
            key: value for key, value in evidence.items() if key != 'generation'})
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_head_only_checkpoint_refuses(self):
        import owner_channel
        evidence = dict(self.evidence)
        checkpoint = json.loads(base64.b64decode(evidence['checkpoint_b64']))
        evidence['checkpoint_b64'] = base64.b64encode(
            self._json({'head': checkpoint['head']})).decode()
        evidence['generation'] = self._digest({
            key: value for key, value in evidence.items() if key != 'generation'})
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_checkpoint_with_extra_key_refuses(self):
        import owner_channel
        evidence = dict(self.evidence)
        checkpoint = json.loads(base64.b64decode(evidence['checkpoint_b64']))
        checkpoint['extra'] = 'reject'
        evidence['checkpoint_b64'] = base64.b64encode(self._json(checkpoint)).decode()
        evidence['generation'] = self._digest({
            key: value for key, value in evidence.items() if key != 'generation'})
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_worker_archive_permissions_are_checked(self):
        import owner_channel
        self.fixture['receipt'].chmod(0o644)
        with self.assertRaisesRegex(ValueError, '^unsafe Telegram archive permissions/owner$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_receipt_set_difference_refuses(self):
        import owner_channel
        evidence = dict(self.evidence)
        evidence['telegram_receipts'] = dict(evidence['telegram_receipts'])
        evidence['telegram_receipts']['999999'] = base64.b64encode(b'{}').decode()
        evidence['generation'] = self._digest({
            key: value for key, value in evidence.items() if key != 'generation'})
        self.publish_evidence(evidence)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_marker_uid_grammar_refuses(self):
        import decision_inventory
        record = {
            'version': 1,
            'generation': self.inventory['generation'],
            'files': self.inventory['files'],
            'owner_evidence': dict(self.evidence),
        }
        ledger = self.fixture['ledger'].read_text().replace(
            'update_id=' + self.fixture['update_id'], 'update_id=00' + self.fixture['update_id'])
        record['owner_evidence']['ledger_b64'] = base64.b64encode(ledger.encode()).decode()
        record['owner_evidence']['generation'] = self._digest({
            key: value for key, value in record['owner_evidence'].items()
            if key != 'generation'})
        self.publish_evidence(record['owner_evidence'])
        with self.assertRaisesRegex(ValueError, '^owner receipt marker invalid$'):
            decision_inventory.read_worker_evidence(self.state, record)

    def test_worker_origin_wins_without_selected_span(self):
        import decision_inventory
        import owner_channel
        rows = [list(row) for row in self.rows]
        first = next(row for row in rows if json.loads(row[4]) == self.block)
        second = list(first)
        second.append('worker')
        rows.append(second)
        with mock.patch.object(decision_inventory, 'read_worker_evidence',
                               side_effect=ValueError('worker path selected')):
            with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
                owner_channel.require(self.block, rows, state=self.state)

    def test_worker_evidence_row_count_must_match(self):
        import decision_inventory
        import owner_channel
        self.fixture['receipt'].chmod(0o600)
        validated = decision_inventory.read_worker_evidence(
            self.state,
            {
                'version': 1,
                'generation': self.inventory['generation'],
                'files': self.inventory['files'],
                'owner_evidence': self.evidence,
            },
        )
        worker_rows = self.worker_rows()
        longer_chain = dict(
            validated,
            chain_rows=validated['chain_rows'] + [list(validated['chain_rows'][-1])])
        cases = (
            (worker_rows, longer_chain),
            (worker_rows + [list(worker_rows[-1])], validated),
        )
        for rows, evidence in cases:
            with self.subTest(row_count=len(rows)):
                with mock.patch.object(
                        decision_inventory, 'read_worker_evidence', return_value=evidence):
                    with self.assertRaisesRegex(
                            ValueError, '^worker owner evidence invalid$'):
                        owner_channel.require(self.block, rows, state=self.state,
                                              selected_span=self.span)

    def test_worker_origin_without_telegram_marker_refuses(self):
        import owner_channel
        row = next(row for row in self.rows if not owner_channel.MARKER.search(row[4]))
        rows = [list(item) for item in self.rows]
        selected = next(item for item in rows if item[1] == row[1])
        selected.append('worker')
        block = json.loads(row[4])
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(block, rows, state=self.state, selected_span=row[1])

    def test_sidecar_inventory_and_decision_bytes_must_match(self):
        import owner_channel
        paths = {path.name: path.read_bytes() for path in self.state.iterdir() if path.is_file()}
        paths['owner-telegram/' + self.fixture['receipt'].name] = self.fixture['archive']
        sidecar_path = self.state / 'decision-owner-evidence.json'
        inventory_path = self.state / 'decision-inventory.json'
        sidecar_calls = 0

        def changed_sidecar(path, missing=None):
            nonlocal sidecar_calls
            if path == sidecar_path:
                sidecar_calls += 1
                if sidecar_calls == 2:
                    return b'{}'
            key = path.name if path.parent == self.state else path.parent.name + '/' + path.name
            return paths.get(key, missing)

        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  read_file=changed_sidecar, selected_span=self.span)

        inventory_calls = 0

        def changed_inventory(path, missing=None):
            nonlocal inventory_calls
            if path == inventory_path:
                inventory_calls += 1
                if inventory_calls == 2:
                    return b'{}'
            key = path.name if path.parent == self.state else path.parent.name + '/' + path.name
            return paths.get(key, missing)

        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  read_file=changed_inventory, selected_span=self.span)

        decision_path = self.state / 'fix-round-limit'
        decision_path.write_bytes(b'7\n')
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_invalid_base64_refuses(self):
        import owner_channel
        inventory = dict(self.inventory)
        inventory['files'] = dict(self.inventory['files'])
        name = next(iter(inventory['files']))
        inventory['files'][name] = '%%%'
        import decision_inventory
        inventory['generation'] = decision_inventory.snapshot_digest(inventory['files'])
        (self.state / name).write_bytes(b'')
        self.publish_evidence(self.evidence, inventory)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_symlinked_decision_file_refuses(self):
        import owner_channel
        target = self.root / 'decision-target'
        target.write_bytes((self.state / 'fix-round-limit').read_bytes())
        (self.state / 'fix-round-limit').unlink()
        (self.state / 'fix-round-limit').symlink_to(target)
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)

    def test_verified_row_comparison_checks_chain_digest(self):
        import owner_channel
        rows = self.worker_rows()
        selected = next(row for row in rows if row[1] == self.span)
        selected[3] = '0' * 64
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, rows, state=self.state,
                                  selected_span=self.span)

    def test_verified_row_comparison_checks_origin_when_present(self):
        import owner_channel
        import decision_inventory
        self.fixture['receipt'].chmod(0o600)
        evidence_rows = [list(row) + ['worker'] for row in self.rows]
        evidence_row = next(row for row in evidence_rows if row[1] == self.span)
        evidence_row[5] = 'central'
        rows = self.worker_rows()
        validated = {
            'rows': [],
            'chain_rows': evidence_rows,
            'receipts': {self.fixture['update_id']: self.fixture['archive']},
        }
        with mock.patch.object(
                decision_inventory, 'read_worker_evidence', return_value=validated):
            with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
                owner_channel.require(self.block, rows, state=self.state,
                                      selected_span=self.span)

    def test_central_six_column_row_keeps_legacy_receipt_input_set(self):
        import owner_channel
        row = next(row for row in self.rows if json.loads(row[4]) == self.block)
        central_rows = [list(item) for item in self.rows]
        selected = next(item for item in central_rows if item[1] == row[1])
        selected.append('central')
        mode = self.state / 'owner-approval-mode'
        mode.write_bytes(b'both\n')
        receipt = self.fixture['receipt']
        inputs = {}

        def provider(path, missing=None):
            inputs[str(path)] = missing
            if path == mode:
                return b'both\n'
            if path == receipt:
                return self.fixture['archive']
            if path.name == 'owner-telegram-state.json':
                return b''
            raise AssertionError('unexpected central provider read: ' + str(path))

        owner_channel.require(self.block, central_rows, state=self.state, read_file=provider,
                              selected_span=self.span)
        self.assertEqual(set(inputs), {
            str(mode), str(receipt), str(self.state / 'owner-telegram-state.json')})

if __name__ == '__main__':
    unittest.main()
