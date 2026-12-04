"""Bound and validate Telegram archives at the owner verification boundary."""
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

from sup.tests.support.p044_owner_evidence import prepare_owner_evidence


class OwnerChannelArchiveBounds(unittest.TestCase):
    LIMIT = 1048576

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.fixture = prepare_owner_evidence(self.root / 'tasks', self.state, archive_size=self.LIMIT)
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'archive_test_chain', SUP / 'owner-ledger-chain.py')
        self.chain = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.chain)
        self.rows = self.chain.decode(self.fixture['chain'].read_text())
        import owner_channel
        self.block = next(json.loads(row[4]) for row in self.rows
                          if owner_channel.MARKER.search(row[4]))
        self.row = next(row for row in self.rows if json.loads(row[4]) == self.block)
        self.archive = self.fixture['receipt']
        self.original = self.archive.read_bytes()

    def set_bytes(self, value):
        self.archive.write_bytes(value)
        self.archive.chmod(0o600)
        import owner_channel
        digest = hashlib.sha256(value).hexdigest()
        self.row[4] = owner_channel.MARKER.sub(
            lambda match: match.group(0).replace(match.group(4), digest), self.row[4])
        self.block = json.loads(self.row[4])

    def require(self, **kwargs):
        import owner_channel
        return owner_channel.require(self.block, self.rows, state=self.state, **kwargs)

    def padded(self, size):
        value = self.original + b' ' * (size - len(self.original))
        self.set_bytes(value)
        return value

    def test_exact_limit_archive_is_accepted(self):
        self.padded(self.LIMIT)
        self.require()

    def test_oversized_archive_refuses_before_parse(self):
        self.padded(self.LIMIT + 1)
        with mock.patch('owner_channel.json.loads') as loads:
            with self.assertRaises(ValueError) as caught:
                self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)
        self.assertFalse(any(call.args and call.args[0] == self.archive.read_bytes()
                             for call in loads.call_args_list))

    def test_symlink_archive_is_refused(self):
        target = self.archive.with_name('target.json')
        target.write_bytes(self.original)
        self.archive.unlink()
        self.archive.symlink_to(target)
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_dangling_symlink_archive_is_refused(self):
        self.archive.unlink()
        self.archive.symlink_to(self.archive.with_name('missing.json'))
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_fifo_archive_is_refused_without_hanging(self):
        self.archive.unlink()
        os.mkfifo(self.archive)
        caught = []

        def require():
            try:
                self.require()
            except Exception as error:
                caught.append(error)

        worker = threading.Thread(target=require, daemon=True)
        worker.start()
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(len(caught), 1)
        self.assertIs(type(caught[0]), ValueError)
        self.assertEqual(str(caught[0]),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_directory_archive_is_refused(self):
        self.archive.unlink()
        self.archive.mkdir()
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_non_eloop_oserror_is_not_mapped_to_bounded_record_refusal(self):
        import owner_channel
        import repair_lifecycle.records
        with mock.patch.object(repair_lifecycle.records, 'read', side_effect=PermissionError('denied')):
            with self.assertRaises(PermissionError):
                owner_channel._read_archive(self.archive)

    def test_missing_archive_still_raises_file_not_found(self):
        self.archive.unlink()
        import owner_channel
        with self.assertRaises(FileNotFoundError):
            owner_channel._read_archive(self.archive)
        with self.assertRaises(FileNotFoundError):
            self.require()

    def test_archive_limit_is_literal(self):
        import owner_channel
        self.assertEqual(owner_channel._ARCHIVE_LIMIT, 1048576)

    def test_utf16_archive_is_rejected(self):
        self.archive.write_bytes(json.dumps(json.loads(self.original.decode())).encode('utf-16'))
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception), 'Telegram archive is not valid UTF-8')

    def test_invalid_utf8_inside_json_string_is_rejected(self):
        document = json.loads(self.original.decode('utf-8'))
        document['padding'] = 'PLACEHOLDER'
        encoded = json.dumps(document, ensure_ascii=False).encode('utf-8')
        self.set_bytes(encoded.replace(b'PLACEHOLDER', b'\xff'))
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception), 'Telegram archive is not valid UTF-8')

    def test_valid_utf8_json_string_twin_is_accepted(self):
        document = dict(json.loads(self.original.decode('utf-8')), padding='valid-€')
        self.set_bytes(json.dumps(document, ensure_ascii=False).encode('utf-8'))
        self.require()

    def test_non_object_roots_keep_type_error_on_main(self):
        for value in (b'[1]', b'null'):
            with self.subTest(value=value):
                self.set_bytes(value)
                with self.assertRaises(TypeError):
                    self.require()

    def test_deep_array_nesting_is_invalid_json(self):
        self.set_bytes(b'[' * 100000)
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception), 'Telegram archive is not valid JSON')

    def test_deep_object_nesting_is_invalid_json(self):
        self.set_bytes(b'{"a":' * 100000 + b'0' + b'}' * 100000)
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception), 'Telegram archive is not valid JSON')

    def test_oversized_worker_snapshot_refuses_before_hash(self):
        supplied = self.original + b' ' * (self.LIMIT + 1 - len(self.original))
        seen = []

        def reader(path, missing=None):
            if path.parent.name == 'owner-telegram':
                return supplied
            if path.name == 'decision-inventory.json':
                return b'{}'
            return missing

        import owner_channel
        with mock.patch.object(owner_channel.hashlib, 'sha256', side_effect=seen.append):
            with self.assertRaises(ValueError) as caught:
                owner_channel.require(self.block, self.rows, state=self.state,
                                      read_file=reader)
        self.assertEqual(str(caught.exception), 'Telegram archive exceeds byte limit')
        self.assertEqual(seen, [])

    def worker_evidence(self, receipt):
        import decision_inventory
        (self.state / 'fix-round-limit').write_bytes(b'8\n')
        evidence = {
            'ledger_b64': base64.b64encode(self.fixture['ledger'].read_bytes()).decode(),
            'chain_b64': base64.b64encode(self.fixture['chain'].read_bytes()).decode(),
            'checkpoint_b64': base64.b64encode(self.fixture['checkpoint'].read_bytes()).decode(),
            'telegram_receipts': {uid: base64.b64encode(
                receipt if uid == self.fixture['update_id'] else value).decode()
                for uid, value in self.fixture['archives'].items()},
        }
        evidence['generation'] = hashlib.sha256(json.dumps(
            evidence, sort_keys=True, separators=(',', ':'),
            ensure_ascii=False).encode()).hexdigest()
        files = decision_inventory.snapshot(self.state)['files']
        inventory = {'version': 1, 'generation': decision_inventory.snapshot_digest(files), 'files': files}
        self.state.joinpath('decision-inventory.json').write_bytes(
            json.dumps(inventory, sort_keys=True).encode())
        sidecar = json.dumps(evidence, sort_keys=True, separators=(',', ':')).encode()
        self.state.joinpath('decision-owner-evidence.json').write_bytes(sidecar)
        binding = {'inventory_sha256': hashlib.sha256(
            self.state.joinpath('decision-inventory.json').read_bytes()).hexdigest(),
            'evidence_sha256': hashlib.sha256(sidecar).hexdigest()}
        self.state.joinpath('decision-owner-evidence.binding.json').write_bytes(
            json.dumps(binding, sort_keys=True).encode())
        rows = [list(row) for row in self.rows]
        next(row for row in rows if json.loads(row[4]) == self.block).append('worker')
        return rows

    def test_worker_central_archive_over_limit_refuses_exactly(self):
        rows = self.worker_evidence(self.original)
        self.archive.write_bytes(self.original + b' ')
        with self.assertRaises(ValueError) as caught:
            self.require_rows(rows)
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_worker_central_archive_at_limit_is_accepted(self):
        self.require_rows(self.worker_evidence(self.padded(self.LIMIT)))

    def require_rows(self, rows):
        import owner_channel
        return owner_channel.require(self.block, rows, state=self.state)

    def test_exact_limit_supplied_worker_snapshot_is_accepted(self):
        rows = self.worker_evidence(self.original)
        self.archive.unlink()

        def reader(path, missing=None):
            if path == self.fixture['receipt']:
                return self.original
            return path.read_bytes() if path.is_file() else missing

        import owner_channel
        owner_channel.require(self.block, rows, state=self.state, read_file=reader)

    def test_archive_digest_and_fields_use_one_capture(self):
        captured = self.archive.read_bytes()
        self.archive.chmod(0o600)
        original_hash = hashlib.sha256
        hashed = []

        def digest(value):
            hashed.append(value)
            return original_hash(value)

        import owner_channel
        with mock.patch.object(owner_channel.hashlib, 'sha256', side_effect=digest):
            with mock.patch.object(owner_channel.json, 'loads', wraps=json.loads) as loads:
                self.require()
        archive_hash = next(value for value in hashed if value == captured)
        archive_parse = next(call.args[0] for call in loads.call_args_list
                             if call.args and call.args[0] == captured)
        self.assertIs(archive_parse, archive_hash)
