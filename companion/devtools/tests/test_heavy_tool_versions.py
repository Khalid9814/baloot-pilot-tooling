"""Fail-closed tool provenance with real, isolated worker processes."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import heavy_receipts
from tests import test_heavy


from tests.heavy_tool_fixtures import TOOL_PATHS, versions, verify_fixture


class HeavyToolVersionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='heavy-tool-versions-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.script = test_heavy.HeavyAsyncTests().isolated_script(temporary.name)
        self.allowlist = verify_fixture(self.root)
        self.env = {**os.environ, 'BALOOT_HEAVY_JOB_DIR': str(self.root / 'jobs'),
                    'BALOOT_LOADGOV_LOG': str(self.root / 'loadgov.log'), 'BALOOT_QUALIFY': '0'}
        self.env.pop('HEAVY_SLOT_TOKEN', None)
        self.env.pop('BALOOT_HEAVY_RECEIPT', None)

    def run_job(self, code, asynchronous=False):
        result = subprocess.run([str(self.script), *(['submit'] if asynchronous else []),
                                 'python3', '-B', '-c', code], env=self.env,
                                capture_output=True, text=True, timeout=20)
        if asynchronous:
            self.assertEqual(result.returncode, 0, result.stderr)
            job = result.stdout.split('job_id=', 1)[1].splitlines()[0]
            result = subprocess.run([str(self.script), 'wait', job], env=self.env,
                                    capture_output=True, text=True, timeout=20)
            directory = self.root / 'jobs' / ('job-' + job)
        else:
            directory = max((self.root / 'jobs').glob('job-*'), key=lambda p: p.stat().st_mtime_ns)
        return result, json.loads((directory / 'receipt.json').read_text()), directory

    def test_tool_bytes_change_mid_job_is_not_evidence(self):
        for name in TOOL_PATHS:
            for asynchronous in (False, True):
                with self.subTest(tool=name, asynchronous=asynchronous):
                    path = self.root / name
                    original = path.read_bytes()
                    before = versions(self.root)
                    try:
                        code = (f'from pathlib import Path; p=Path({str(path)!r}); '
                                "p.write_bytes(p.read_bytes()+b'\\n# changed mid-job\\n')")
                        result, receipt, _ = self.run_job(code, asynchronous)
                        self.assertEqual(result.returncode, 76, result.stdout + result.stderr)
                        self.assertFalse(receipt['evidence_eligible'])
                        self.assertFalse(receipt['tool_versions_stable'])
                        self.assertEqual(receipt['tool_versions']['start'], before)
                        self.assertEqual(receipt['tool_versions']['end'], versions(self.root))
                        self.assertTrue(any('TOOL_VERSION_MISMATCH' in e
                                            for e in receipt['provenance_errors']))
                        self.assertEqual(receipt['child_exit_code'], 0)
                    finally:
                        path.write_bytes(original)

    def test_set_not_in_allowlist_is_not_evidence(self):
        self.allowlist.write_text(json.dumps({'schema_version': 1, 'versions': []}))
        for asynchronous in (False, True):
            with self.subTest(asynchronous=asynchronous):
                result, receipt, _ = self.run_job('raise SystemExit(7)', asynchronous)
                self.assertEqual(result.returncode, 76, result.stdout + result.stderr)
                self.assertFalse(receipt['evidence_eligible'])
                self.assertTrue(receipt['tool_versions_stable'])
                self.assertEqual(receipt['tool_version_status'], 'UNVERIFIED_TOOLS')
                self.assertEqual(receipt['child_exit_code'], 7)

    def test_verified_unchanged_tools_keep_child_result_and_exact_hashes(self):
        policy = self.allowlist.read_bytes()
        for asynchronous in (False, True):
            for raw in (0, 7):
                with self.subTest(asynchronous=asynchronous, raw=raw):
                    result, receipt, _ = self.run_job(f'raise SystemExit({raw})', asynchronous)
                    self.assertEqual(result.returncode, raw, result.stdout + result.stderr)
                    self.assertTrue(receipt['evidence_eligible'])
                    self.assertTrue(receipt['tool_versions_stable'])
                    self.assertEqual(receipt['tool_version_status'], 'VERIFIED_TOOLS')
                    self.assertEqual(receipt['tool_versions'],
                                     {'start': versions(self.root), 'end': versions(self.root)})
        self.assertEqual(self.allowlist.read_bytes(), policy, 'workers must never approve versions')

    def test_atomic_tool_replacement_mid_job_is_not_evidence(self):
        path = self.root / 'devtools/heavy_slots.py'
        code = (f'from pathlib import Path; p=Path({str(path)!r}); q=p.with_suffix(".new"); '
                'q.write_bytes(p.read_bytes()+b"\\n# atomic install\\n"); q.replace(p)')
        result, receipt, _ = self.run_job(code, asynchronous=True)
        self.assertEqual(result.returncode, 76, result.stdout + result.stderr)
        self.assertFalse(receipt['evidence_eligible'])
        self.assertFalse(receipt['tool_versions_stable'])
        self.assertIn('TOOL_VERSION_MISMATCH', ' '.join(receipt['provenance_errors']))

    def test_old_receipt_without_versions_is_never_valid(self):
        directory = self.root / 'job-legacy'
        directory.mkdir()
        path = directory / 'receipt.json'
        path.write_text(json.dumps({'start_utc': heavy_receipts.utc(),
            'end_utc': heavy_receipts.utc(), 'validity': 'VALID', 'state': 'succeeded',
            'exit_code': 0, 'child_exit_code': 0, 'evidence_eligible': True}))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(heavy_receipts.completion_exit(directory, 0), 76)
        receipt = json.loads(path.read_text())
        self.assertFalse(receipt['evidence_eligible'])
        self.assertEqual(receipt['tool_version_status'], 'UNKNOWN_TOOL_VERSION')
        self.assertNotEqual(receipt['validity'], 'VALID')
        self.assertIsNone(receipt['tool_versions']['start'])


class ToolInspectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='tool-inspection-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.versions = {Path(name).name: hashlib.sha256(name.encode()).hexdigest()
                         for name in TOOL_PATHS}
        self.allowlist = self.root / 'verified.json'
        self.allowlist.write_text(json.dumps({'schema_version': 1, 'versions': [
            {'label': 'supervisor test approval', 'tool_versions': self.versions}]}))
        self.receipt = {'validity': 'VALID', 'evidence_eligible': True, 'provenance_errors': [],
                        'tool_versions': {'start': self.versions, 'end': self.versions},
                        'tool_versions_stable': True}

    def inspect(self, receipt=None):
        return heavy_receipts.inspect_receipt(self.receipt if receipt is None else receipt, self.allowlist)

    def test_exact_complete_set_is_verified_and_does_not_mutate_inputs(self):
        before = json.dumps(self.receipt, sort_keys=True)
        policy = self.allowlist.read_bytes()
        report = self.inspect()
        self.assertEqual(report['tool_version_status'], 'VERIFIED_TOOLS')
        self.assertTrue(report['evidence_eligible'])
        self.assertTrue(report['tool_versions_stable'])
        self.assertEqual(json.dumps(self.receipt, sort_keys=True), before)
        self.assertEqual(self.allowlist.read_bytes(), policy)
        for validity in ('INVALID_UNKNOWN', 'INVALID_SUSPENDED'):
            report = self.inspect({**self.receipt, 'validity': validity})
            self.assertFalse(report['evidence_eligible'])
            self.assertEqual(report['validity'], validity)

    def test_missing_and_malformed_allowlist_is_never_evidence(self):
        policies = [None, '{', '[]', 'null', '{}',
                    json.dumps({'schema_version': True, 'versions': []}),
                    json.dumps({'schema_version': 2, 'versions': []}),
                    json.dumps({'schema_version': 1, 'versions': {}}),
                    json.dumps({'schema_version': 1, 'versions': [None]}),
                    json.dumps({'schema_version': 1, 'versions': [
                        {'label': 'bad', 'tool_versions': {}}]}),
                    json.dumps({'schema_version': 1, 'versions': [
                        {'label': '', 'tool_versions': self.versions}]})]
        for policy in policies:
            with self.subTest(policy=policy):
                if policy is None:
                    self.allowlist.unlink()
                else:
                    self.allowlist.write_text(policy)
                report = self.inspect()
                self.assertFalse(report['evidence_eligible'])
                self.assertEqual(report['tool_version_status'], 'UNVERIFIED_TOOLS')
                self.assertNotEqual(report['validity'], 'VALID')
                self.assertTrue(any('UNVERIFIED_TOOLS' in e for e in report['provenance_errors']))

    def test_partial_malformed_or_missing_hashes_and_flags_are_unknown(self):
        for side in ('start', 'end'):
            for value in (None, {}, [], 'a' * 64, {**self.versions, 'extra.py': 'a' * 64},
                          {**self.versions, 'heavy.sh': 'A' * 64},
                          {**self.versions, 'heavy.sh': 'g' * 64},
                          {**self.versions, 'heavy.sh': 'a' * 63},
                          {**self.versions, 'heavy.sh': None}):
                with self.subTest(side=side, value=value):
                    receipt = {**self.receipt, 'tool_versions': {**self.receipt['tool_versions'], side: value}}
                    report = self.inspect(receipt)
                    self.assertFalse(report['evidence_eligible'])
                    self.assertFalse(report['tool_versions_stable'])
                    self.assertEqual(report['tool_version_status'], 'UNKNOWN_TOOL_VERSION')
        for flag in (None, False, 1, 'true'):
            report = self.inspect({**self.receipt, 'tool_versions_stable': flag})
            self.assertFalse(report['evidence_eligible'])
            self.assertEqual(report['tool_version_status'], 'UNKNOWN_TOOL_VERSION')

    def test_allowlisted_but_different_endpoints_never_verify_even_with_cached_label(self):
        end = {**self.versions, 'heavy.sh': 'f' * 64}
        self.allowlist.write_text(json.dumps({'schema_version': 1, 'versions': [
            {'label': 'start', 'tool_versions': self.versions}, {'label': 'end', 'tool_versions': end}]}))
        receipt = {**self.receipt, 'tool_versions': {'start': self.versions, 'end': end},
                   'tool_version_status': 'VERIFIED_TOOLS'}
        report = self.inspect(receipt)
        self.assertFalse(report['evidence_eligible'])
        self.assertFalse(report['tool_versions_stable'])
        self.assertEqual(report['tool_version_status'], 'UNVERIFIED_TOOLS')
        self.assertIn('TOOL_VERSION_MISMATCH', ' '.join(report['provenance_errors']))

    def test_read_only_cli_marks_legacy_unknown_without_rewriting_receipt(self):
        path = self.root / 'receipt.json'
        path.write_text(json.dumps({'validity': 'VALID', 'evidence_eligible': True}))
        before, modified = path.read_bytes(), path.stat().st_mtime_ns
        result = subprocess.run(['python3', '-B', heavy_receipts.__file__, '--inspect', str(path)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['tool_version_status'], 'UNKNOWN_TOOL_VERSION')
        self.assertEqual(report['tool_versions'], {'start': None, 'end': None})
        self.assertFalse(report['evidence_eligible'])
        self.assertEqual(report['validity'], 'INVALID_UNKNOWN')
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), (before, modified))

    def test_unavailable_schema_validator_fails_closed(self):
        with mock.patch.object(heavy_receipts, 'Draft202012Validator', None):
            report = self.inspect()
        self.assertFalse(report['evidence_eligible'])
        self.assertFalse(report['tool_versions_stable'])
        self.assertEqual(report['tool_version_status'], 'UNKNOWN_TOOL_VERSION')

    def test_snapshot_records_each_unreadable_tool_instead_of_aborting(self):
        snapshot, errors = heavy_receipts.tool_snapshot(self.root)
        self.assertEqual(set(snapshot), {Path(name).name for name in TOOL_PATHS})
        self.assertTrue(all(digest is None for digest in snapshot.values()))
        self.assertEqual(len(errors), 4)
        self.assertTrue(all(error.startswith('TOOL_VERSION_UNAVAILABLE:') for error in errors))


if __name__ == '__main__':
    unittest.main()
