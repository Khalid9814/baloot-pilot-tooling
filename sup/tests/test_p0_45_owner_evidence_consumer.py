"""Verified worker rows require a complete, bound owner evidence generation."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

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

    def test_central_receipt_input_set_unchanged(self):
        import owner_channel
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

        owner_channel.require(self.block, self.rows, state=self.state, read_file=provider,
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

    def test_evidence_generation_and_receipt_digest_are_checked(self):
        import owner_channel
        evidence = dict(self.evidence)
        evidence['telegram_receipts'] = dict(evidence['telegram_receipts'])
        evidence['telegram_receipts'][self.fixture['update_id']] = base64.b64encode(b'{}').decode()
        evidence['generation'] = self._digest({key: value for key, value in evidence.items()
                                                if key != 'generation'})
        sidecar = self._json(evidence)
        (self.state / 'decision-owner-evidence.json').write_bytes(sidecar)
        self.binding['evidence_sha256'] = hashlib.sha256(sidecar).hexdigest()
        (self.state / 'decision-owner-evidence.binding.json').write_bytes(self._json(self.binding))
        with self.assertRaisesRegex(ValueError, '^worker owner evidence invalid$'):
            owner_channel.require(self.block, self.worker_rows(), state=self.state,
                                  selected_span=self.span)


if __name__ == '__main__':
    unittest.main()
