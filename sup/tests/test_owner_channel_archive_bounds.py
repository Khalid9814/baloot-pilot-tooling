"""Bound and validate Telegram archives at the owner verification boundary."""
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


class OwnerChannelArchiveBounds(unittest.TestCase):
    LIMIT = 1024 * 1024

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'state'
        self.state.mkdir()
        self.fixture = prepare_owner_evidence(self.root / 'tasks', self.state)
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

    def require(self, **kwargs):
        import owner_channel
        return owner_channel.require(self.block, self.rows, state=self.state, **kwargs)

    def padded(self, size):
        value = self.original + b' ' * (size - len(self.original))
        self.archive.write_bytes(value)
        self.archive.chmod(0o600)
        import owner_channel
        row = next(row for row in self.rows if json.loads(row[4]) == self.block)
        digest = hashlib.sha256(value).hexdigest()
        row[4] = owner_channel.MARKER.sub(
            lambda match: match.group(0).replace(match.group(4), digest), row[4])
        self.block = json.loads(row[4])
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
        link = self.archive.with_name('link.json')
        link.symlink_to(self.archive)
        self.archive.unlink()
        link.rename(self.archive)
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_directory_archive_is_refused(self):
        self.archive.unlink()
        self.archive.mkdir()
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception),
                         'regular bounded repair record required: ' + self.archive.name)

    def test_utf16_archive_is_rejected(self):
        self.archive.write_bytes(json.dumps(json.loads(self.original.decode())).encode('utf-16'))
        self.archive.chmod(0o600)
        with self.assertRaises(ValueError) as caught:
            self.require()
        self.assertEqual(str(caught.exception), 'Telegram archive is not valid UTF-8')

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


if __name__ == '__main__':
    unittest.main()
