import os
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import ARTIFACT_LIMITS, access_events, artifact_limit, read_artifact
from isolation_policy import digest
from sup.tests.retained_isolation_fixture import retained


class BoundedAuditReaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.dirfd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY)

    def tearDown(self):
        os.close(self.dirfd)
        self.tmp.cleanup()

    def test_regular_file_accepted(self):
        (self.root / 'member').write_bytes(b'ok')
        self.assertEqual(read_artifact(self.dirfd, 'member', 2), b'ok')

    def test_exact_cap_is_accepted(self):
        (self.root / 'member').write_bytes(b'abcd')
        self.assertEqual(read_artifact(self.dirfd, 'member', 4), b'abcd')

    def test_cap_plus_one_refuses(self):
        (self.root / 'member').write_bytes(b'abcde')
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 4)

    def test_symlink_member_refuses(self):
        (self.root / 'source').write_bytes(b'ok')
        (self.root / 'member').symlink_to('source')
        with self.assertRaises(OSError):
            read_artifact(self.dirfd, 'member', 2)

    def test_nonregular_member_refuses(self):
        (self.root / 'member').mkdir()
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 10)

    def test_fifo_member_refuses(self):
        os.mkfifo(self.root / 'member')
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 10)

    def test_missing_member_refuses(self):
        with self.assertRaises(FileNotFoundError):
            read_artifact(self.dirfd, 'missing', 10)

    def test_each_declared_artifact_name_maps_to_its_own_cap(self):
        for name, cap in ARTIFACT_LIMITS.items():
            self.assertEqual(artifact_limit(name), cap)
        self.assertEqual(artifact_limit('trace.123'), artifact_limit('probe.trace'))

    def test_unknown_member_kind_refuses(self):
        with self.assertRaises(ValueError):
            artifact_limit('unknown.bin')

    def test_directory_fd_reader_uses_named_member(self):
        (self.root / 'member').write_bytes(b'directory-bound')
        moved = self.root.with_name(self.root.name + '-moved')
        self.root.rename(moved)
        self.root.mkdir()
        (self.root / 'member').write_bytes(b'path-reopened')
        self.assertEqual(read_artifact(self.dirfd, 'member', 20), b'directory-bound')
        shutil.rmtree(moved)

    def test_valid_retained_setup_cli_verifies(self):
        with retained('setup') as evidence:
            config = json.loads((evidence / 'config.json').read_text())
            receipt = json.loads((evidence / 'receipt.json').read_text())
            events, complete = access_events(evidence, config, receipt['mode'])
            self.assertTrue(complete)
            (evidence / 'access.json').write_text(json.dumps(events, indent=2) + '\n')
            receipt.update(launcher_complete=True, exit_code=0, reason=None,
                           config_hash=digest(config),
                           files={path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                                  for path in evidence.iterdir()
                                  if path.is_file() and path.name != 'receipt.json'})
            (evidence / 'receipt.json').write_text(json.dumps(receipt, indent=2) + '\n')
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', BALoot='')
            result = subprocess.run(
                [sys.executable, '-B', str(Path(__file__).resolve().parents[1] / 'isolate.py'), '--verify', str(evidence)],
                env=env, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
