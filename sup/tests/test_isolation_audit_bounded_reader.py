import os
import ast
from pathlib import Path
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import (ARTIFACT_LIMITS, access_events, artifact_limit,
                             read_artifact, seal, sha, trace_complete, verify)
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
        # A directory's st_size is small; only S_ISREG can reject this member.
        with self.assertRaises(ValueError):
            read_artifact(self.dirfd, 'member', 1 << 60)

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

    def test_name_validation_refuses_nonmember_names(self):
        for name in ('/', '.', '..', 'sub/member'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                read_artifact(self.dirfd, name, 10)

    def test_sha_uses_bounded_reader_for_oversize_and_symlink_members(self):
        oversized = self.root / 'answer.sha256'
        with oversized.open('wb') as stream:
            stream.truncate(ARTIFACT_LIMITS['answer.sha256'] + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            sha(oversized)
        oversized.unlink()
        (self.root / 'source').write_bytes(b'ok')
        oversized.symlink_to('source')
        with self.assertRaises(OSError):
            sha(oversized)

    def test_verify_uses_bounded_reader_for_receipt(self):
        receipt = self.root / 'receipt.json'
        with receipt.open('wb') as stream:
            stream.truncate(ARTIFACT_LIMITS['receipt.json'] + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            verify(self.root)

    def test_trace_complete_uses_bounded_reader(self):
        trace = self.root / 'trace.123'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
            trace_complete(trace)

    def test_access_events_uses_bounded_reader_for_trace(self):
        trace = self.root / 'trace.123'
        with trace.open('wb') as stream:
            stream.truncate(artifact_limit(trace.name) + 1)
        # Skip trace validation so this independently exercises access_events'
        # own per-trace reads, which otherwise stop in trace_complete first.
        with patch('isolation_audit.trace_complete', return_value=True), \
                patch('isolation_audit.process_coverage', return_value=True):
            with self.assertRaisesRegex(ValueError, 'exceeds byte limit'):
                access_events(self.root, {}, 'prove')

    def test_seal_accepts_each_newly_declared_producer_name(self):
        names = (
            'answer.rejected.md', 'analysis-rejected.bin',
            'analysis-rejection.json', 'probe.failure',
            'shadow-incomplete.txt', 'shadow-trace-capped.txt',
            'shadow.done.tmp',
        )
        for name in names:
            with self.subTest(name=name):
                (self.root / name).write_bytes(b'x')
        receipt = seal(self.root, {}, 'run', 'enforce', 1, False)
        self.assertEqual(set(receipt['files']), set(names))

    def test_every_literal_evidence_write_name_has_a_limit(self):
        source_root = Path(__file__).resolve().parents[1]
        producer_files = [source_root / 'isolate.py', *sorted((source_root / 'isolate_parts').glob('*.py'))]
        # Collect literal basenames joined to the evidence path variables used
        # by the launcher and its evidence-producing parts.
        names = set()

        def evidence_path(node):
            if isinstance(node, ast.Name) and node.id in {'evidence', 'directory'}:
                return True
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                return evidence_path(node.left) or evidence_path(node.right)
            return False

        def strings(node):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                yield node.value
            for child in ast.iter_child_nodes(node):
                yield from strings(child)

        for producer in producer_files:
            tree = ast.parse(producer.read_text(), filename=str(producer))
            for node in ast.walk(tree):
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and evidence_path(node):
                    for literal in strings(node):
                        if literal not in {'.', '..', 'trace.', 'probe.trace'} and '/' not in literal and '.' in literal:
                            names.add(literal)
                if not isinstance(node, ast.Call):
                    continue
                # Direct file operations and launcher write helper calls.
                # Dynamic trace.<pid> is covered by artifact_limit's prefix.
                method = node.func.attr if isinstance(node.func, ast.Attribute) else None
                is_launcher_write = isinstance(node.func, ast.Name) and node.func.id == 'write'
                for candidate in ([node.func.value] if method else []) + list(node.args[:1] if is_launcher_write else []):
                    if not evidence_path(candidate):
                        continue
                    for literal in strings(candidate):
                        if literal in {'.', '..', 'trace.', 'probe.trace'} or '/' in literal:
                            continue
                        if '.' in literal and not literal.startswith('.'):
                            names.add(literal)
        missing = sorted(names - set(ARTIFACT_LIMITS))
        self.assertFalse(missing, f'evidence producer names lack ARTIFACT_LIMITS: {missing}')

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
