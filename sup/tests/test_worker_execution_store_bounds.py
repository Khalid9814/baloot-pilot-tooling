"""Bounded capture through real scans and a real landed-source publication."""
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from worker_execution import store
import landing
from worker_execution import ExpectedSource, produce_from_landed, verify_raw
from worker_execution.model import digest, encoded, source_identity


class StoreBounds(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def build_landed_source(self, member_size=None):
        self.commit = 'a' * 40
        self.base = 'b' * 40
        self.contents = {
            'baloot-autopilot3/prep.sh': b'#!/bin/bash\nA=/home/khalid/work/baloot-autopilot3\n',
            'baloot-autopilot3/sup/tests/e2e/expected-failures.json': b'{}\n',
            'codex-tasks/localci/a.bin': b'a' * 80,
            'codex-tasks/localci/z.bin': b'z' * 48,
        }
        if member_size is not None:
            self.contents['codex-tasks/localci/limit.bin'] = b'l' * member_size
        self.modes = {name: 0o555 if name.endswith('.sh') else 0o444
                      for name in self.contents}
        self.types = {name: 'file' for name in self.contents}
        source = source_identity(self.contents, self.commit, self.modes, self.types)
        stage = self.root / 'stage'
        stage.mkdir()
        for name, value in self.contents.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(value)
            path.chmod(self.modes[name])
        (stage / 'generation.json').write_bytes(encoded(
            dict(schema=1, commit=self.commit, generation=source)))
        (stage / 'generation.json').chmod(0o444)
        manifest = landing.inventory(stage)
        report = dict(seconds=1, seams=[dict(name=name, status='PASS',
                      artifacts=[dict(path='private-fixture')])
                      for name in sorted(landing.E2E_SEAMS)])
        receipt = dict(schema=1, manifest=manifest,
                       manifest_sha256=landing.digest(landing.encoded(manifest)),
                       commit=self.commit, previous=self.base, e2e=report,
                       checks=[dict(name='selftest', rc=0), dict(name='e2e', rc=0,
                               report_sha256=landing.digest(landing.encoded(report)))])
        generation = landing.digest(landing.encoded(
            dict(commit=self.commit, manifest=receipt['manifest_sha256'])))
        receipt['generation'] = generation
        self.deployment = self.root / 'landed'
        (self.deployment / 'generations').mkdir(parents=True)
        (self.deployment / 'receipts').mkdir()
        self.generation = self.deployment / 'generations' / generation
        shutil.move(stage, self.generation)
        (self.deployment / 'current').symlink_to('generations/' + generation)
        receipt_path = self.deployment / 'receipts' / (generation + '.json')
        receipt_path.write_bytes(landing.encoded(receipt))
        for parent, _, _ in os.walk(self.generation):
            Path(parent).chmod(0o555)
        self.expected = ExpectedSource(self.commit, source, self.base, generation,
                                       digest(receipt_path.read_bytes()))
        self.destination = self.root / 'raw'

    def make_writable(self):
        for parent, dirs, _ in os.walk(self.root, followlinks=False):
            Path(parent).chmod(0o755)
            for name in dirs:
                path = Path(parent) / name
                if not path.is_symlink():
                    path.chmod(0o755)

    def assert_no_staging(self):
        self.assertEqual(list(self.root.glob('.raw-worker-*')), [])

    def test_scan_uses_call_time_caps(self):
        (self.root/'member').write_bytes(b'12345')
        previous_file, previous_total = store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES
        try:
            store.MAX_FILE_BYTES = 10
            store.MAX_TOTAL_BYTES = 4
            with self.assertRaisesRegex(ValueError, 'exceeds aggregate cap'):
                store.scan(self.root)
        finally:
            store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES = previous_file, previous_total

    def test_regular_debits_shared_aggregate_budget_only_after_success(self):
        first = self.root/'first';first.write_bytes(b'1234')
        second = self.root/'second';second.write_bytes(b'567')
        budget = store.CaptureBudget(6)
        self.assertEqual(store.regular(first, budget)[0], b'1234')
        self.assertEqual(budget.remaining, 2)
        with self.assertRaisesRegex(ValueError, 'exceeds aggregate cap'):
            store.regular(second, budget)
        self.assertEqual(budget.remaining, 2)

    def test_regular_reads_exactly_cap_plus_one_bytes(self):
        path = self.root/'member'
        path.write_bytes(b'bounded input')
        sizes = []
        original = os.fdopen

        class RecordingRead:
            def __init__(self, stream):self.stream = stream
            def __enter__(self):self.stream.__enter__();return self
            def __exit__(self, *args):return self.stream.__exit__(*args)
            def fileno(self):return self.stream.fileno()
            def read(self, size=-1):
                sizes.append(size)
                return self.stream.read(size)

        with patch('worker_execution.store.os.fdopen',
                   side_effect=lambda *args, **kwargs:RecordingRead(original(*args, **kwargs))):
            self.assertEqual(store.regular(path)[0], b'bounded input')
        self.assertEqual(sizes, [store.MAX_FILE_BYTES + 1])

    @unittest.skipUnless(Path('/proc/self/maps').exists(), 'requires Linux procfs')
    def test_proc_regular_file_over_cap(self):
        previous = store.MAX_FILE_BYTES
        try:
            store.MAX_FILE_BYTES = 16
            with self.assertRaisesRegex(ValueError, 'exceeds per-file cap'):
                store.regular(Path('/proc/self/maps'))
        finally:
            store.MAX_FILE_BYTES = previous

    def test_real_landing_exact_file_and_aggregate_limits_publish_and_verify(self):
        self.addCleanup(self.make_writable)
        self.build_landed_source()
        total = sum(map(len, self.contents.values()))
        previous_file, previous_total = store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES
        try:
            store.MAX_FILE_BYTES = 65536
            store.MAX_TOTAL_BYTES = total
            result = produce_from_landed(self.deployment, self.destination, self.expected)
            self.assertEqual(result, verify_raw(self.destination, self.expected))
            for name, value in self.contents.items():
                self.assertEqual((self.destination / name).read_bytes(), value)
            self.assert_no_staging()
        finally:
            store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES = previous_file, previous_total

    def test_real_landing_later_member_over_aggregate_refuses_before_publication(self):
        self.addCleanup(self.make_writable)
        self.build_landed_source()
        previous_file, previous_total = store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES
        try:
            store.MAX_FILE_BYTES = 65536
            # The manifest captures the pilot support files first; this budget
            # admits them and a.bin, then refuses the later z.bin member.
            store.MAX_TOTAL_BYTES = sum(len(value) for name, value in self.contents.items()
                                        if name != 'codex-tasks/localci/z.bin')
            with patch.object(store, 'write_raw', wraps=store.write_raw) as writer:
                with self.assertRaisesRegex(ValueError, 'exceeds aggregate cap'):
                    produce_from_landed(self.deployment, self.destination, self.expected)
                self.assertEqual(writer.call_count, 0)
            self.assertFalse(self.destination.exists())
            self.assert_no_staging()
        finally:
            store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES = previous_file, previous_total

    def test_producer_enforces_exact_per_file_limit_and_limit_plus_one(self):
        previous_file, previous_total = store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES
        original_root = self.root
        try:
            store.MAX_FILE_BYTES = 65536
            store.MAX_TOTAL_BYTES = 1024 * 1024
            for size, succeeds in ((65536, True), (65537, False)):
                with self.subTest(size=size):
                    self.root = original_root / str(size)
                    self.root.mkdir()
                    self.build_landed_source(member_size=size)
                    try:
                        if succeeds:
                            result = produce_from_landed(self.deployment, self.destination, self.expected)
                            self.assertEqual(result, verify_raw(self.destination, self.expected))
                        else:
                            with self.assertRaisesRegex(ValueError, 'exceeds per-file cap'):
                                produce_from_landed(self.deployment, self.destination, self.expected)
                            self.assertFalse(self.destination.exists())
                        self.assert_no_staging()
                    finally:
                        self.make_writable()
        finally:
            self.root = original_root
            store.MAX_FILE_BYTES, store.MAX_TOTAL_BYTES = previous_file, previous_total

    def test_empty_inventory_uses_zero_aggregate_budget(self):
        budgets = []

        class TrackedBudget:
            def __init__(self, remaining):
                self.remaining = remaining
                budgets.append(self)

        previous = store.CaptureBudget
        try:
            store.CaptureBudget = TrackedBudget
            rows, contents = store.scan(self.root)
            self.assertEqual((rows, contents), ({}, {}))
            self.assertEqual(len(budgets), 1)
            self.assertEqual(budgets[0].remaining, store.MAX_TOTAL_BYTES)
        finally:
            store.CaptureBudget = previous


if __name__ == '__main__':
    unittest.main()
