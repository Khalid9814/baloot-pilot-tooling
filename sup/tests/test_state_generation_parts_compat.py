import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SUP = ROOT / 'sup'
if str(SUP) not in sys.path:
    sys.path.insert(0, str(SUP))

import state_generation as sg
import sync_result
from sup.checks.function_extraction import verify
from sup.tests import c2_fixture_runtime


class StateGenerationPartsCompat(unittest.TestCase):
    def test_public_wrappers_match_golden_policy_results(self):
        cases = {
            'two_way': [("evidence-7.md", True), ("last-block-2", True), ("x", False)],
            'central_epoch': [("pr-lifecycle-7.json", True), ("nochange-count-2", True), ("x", False)],
            'central_replica': [
                ("counter-projections/7.json", True),
                ("pr-lifecycle-7.json", True),
                ("nochange-count-2", True),
                ("guidance-7.md", True),
                ("guidance-used-7-a.md", True),
                ("lastclaim-7", True),
                ("x", False),
            ],
            'selected': [
                ("ordinary/file", True),
                ("", False),
                ("/tmp/x", False),
                ("../x", False),
                ("load-level", False),
                ("watchdog", False),
                (".last-clean", False),
                (".last-deep-clean", False),
                ("host-capacity", False),
                ("claims", False),
                ("priority-queue", False),
                ("dedicated-queue", False),
                ("merged", False),
                ("current", False),
                ("main-baseline.json", False),
                ("sknana-log.txt", False),
                ("gh-status.txt", False),
                ("sync-result.json", False),
                ("state-generation.json", False),
                ("claim-outcomes.sqlite3", False),
                ("claim-outcomes.sqlite3-journal", False),
                ("claim-outcomes.sqlite3-wal", False),
                ("claim-outcomes.sqlite3-shm", False),
                ("pr-creations", False),
                ("isolation", False),
                ("gh", False),
                ("gate-logs", False),
                ("git-config-guards", False),
                ("owner-telegram", False),
                ("sknana-working.txt", False),
                ("sknana-working.json", False),
                ("host-deps-sknana.txt", False),
                ("wake-receipts/file", False),
                ("nested/.hidden", False),
                ("nested/file.lock", False),
                ("nested/file.mutex", False),
                ("nested/file.tmp", False),
                ("nested/file.log", False),
                ("priority-task-item", False),
                ("ALERTS-item", False),
                ("claimlock-7", False),
                ("working-7", False),
                ("ESCALATE-7", False),
                ("botreq7", False),
                ("ready-at-7", False),
                ("gatepass-7", False),
                ("arwait-7", False),
                ("mainred-7", False),
                ("load-paused-7", False),
                ("choose-7", False),
                ("github-ci-only-7", False),
                ("owner-approved-github-7", False),
                ("focus-only.txt", False),
                ("no-light-gate-codes", False),
                ("decision-generation.json", False),
                ("decision-current.json", False),
            ],
            'sha': [(b"abc", hashlib.sha256(b"abc").hexdigest())],
            'evidence_pr': [("evidence-42.md", "42"), ("evidence-x.md", None)],
            'evidence_names': [("42", ("evidence-42.md", "evidence-42.md.identity.json"))],
            'revision': [({}, hashlib.sha256(b"{}").hexdigest())],
            'authoritative': [
                ("counter-projections/42.json", "42", True),
                ("fix-round-limit", "42", True),
                ("no-light-gate-codes", "42", True),
                ("focus-only.txt", "42", True),
                ("prep-first.txt", "42", True),
                ("owner-approval-mode", "42", True),
                ("owner-approval-cutover.json", "42", True),
                ("owner-preapproved-github.tsv", "42", True),
                ("evidence-42.md", "42", True),
                ("guidance-42.md", "42", True),
                ("fixcount-42", "42", True),
                ("last-block-42", "42", True),
                ("nochange-real-42", "42", True),
                ("nochange-count-42", "42", True),
                ("nochange-sig-42", "42", True),
                ("pr-lifecycle-42.json", "42", True),
                ("owner-scope-42.md", "42", True),
                ("owner-continue-42.json", "42", True),
                ("owner-approved-github-42.bundle", "42", True),
                ("github-ci-only-42", "42", True),
                ("squash-42.md", "42", True),
                ("packet-amendment-42.json", "42", True),
                ("pending-squash-42.bundle", "42", True),
                ("ESCALATE-42.md.identity.json", "42", True),
                ("owner-grants/continue-42-" + "a" * 64 + ".json", "42", True),
                ("owner-grants/scope-42-" + "b" * 64 + ".json", "42", True),
                ("counter-projections/43.json", "42", False),
                ("random", "42", False),
            ],
            'terminal_authority': [({'files': {}, 'authority': {}}, None, set())],
            'pr_revision': [({'files': {}, 'authority': {}}, "42", hashlib.sha256(b"{}").hexdigest())],
            'bound_evidence': [({}, "42", {}, None, (), False)],
        }
        for name, rows in cases.items():
            fn = getattr(sg, name)
            for row in rows:
                args, expected = row[:-1], row[-1]
                with self.subTest(name=name, args=args):
                    self.assertEqual(fn(*args), expected)
        self.assertIs(sg.central_replica('guidance-7.md'), True)
        self.assertIs(sg.central_epoch('guidance-7.md'), False)
        with self.assertRaises(ValueError) as raised:
            sg.terminal_authority({'files': {'task-terminal/a.json': {'data': 'e30='},
                                                  'task-leases/a.json': {'data': 'e30='}}})
        self.assertEqual((type(raised.exception), str(raised.exception)),
                         (ValueError, 'invalid terminal task PR binding'))

    def test_bound_evidence_matches_each_literal_binding_case(self):
        raw = b'published evidence'
        head = 'a' * 40
        identity = {'pid': 11, 'boot': 'boot-a', 'created': 22}
        sealed = {
            'version': 1,
            'pr': 7,
            'head': head,
            'run': 'prep1.runA',
            'sha256': hashlib.sha256(raw).hexdigest(),
        }
        claim = {'host': 'khalidWorks', 'identity': identity, 'since': 10}
        producer = {
            'host': 'khalidWorks',
            'run': 'prep1.runA',
            'head': head,
            'completed': 12,
        }
        lease = {'host': 'khalidWorks', 'run': 'prep1.runA', 'identity': identity}
        record = {
            'files': {
                'evidence-7.md': {'data': base64.b64encode(raw).decode()},
                'evidence-7.md.identity.json': {
                    'data': base64.b64encode(
                        json.dumps(sealed).encode()
                    ).decode(),
                },
            },
            'custody': {'7': {'producer': producer}},
        }
        empty_sealed = {**sealed, 'sha256': hashlib.sha256(b'').hexdigest()}
        empty_record = {
            **record,
            'files': {
                'evidence-7.md': {'data': ''},
                'evidence-7.md.identity.json': {
                    'data': base64.b64encode(
                        json.dumps(empty_sealed).encode()
                    ).decode(),
                },
            },
        }
        invalid_head = 'invalid-head'
        invalid_head_record = {
            **record,
            'files': {
                **record['files'],
                'evidence-7.md.identity.json': {
                    'data': base64.b64encode(
                        json.dumps({**sealed, 'head': invalid_head}).encode()
                    ).decode(),
                },
            },
            'custody': {
                '7': {
                    'producer': {**producer, 'head': invalid_head},
                },
            },
        }
        cases = [
            (record, '7', claim, head, (lease,), True),
            (empty_record, '7', claim, head, (), False),
            ({**record, 'files': {**record['files'], 'evidence-7.md.identity.json': {
                'data': base64.b64encode(
                    json.dumps({**sealed, 'version': 2}).encode()
                ).decode(),
            }}}, '7', claim, head, (), False),
            ({**record, 'files': {**record['files'], 'evidence-7.md.identity.json': {
                'data': base64.b64encode(
                    json.dumps({**sealed, 'pr': 8}).encode()
                ).decode(),
            }}}, '7', claim, head, (), False),
            ({**record, 'files': {**record['files'], 'evidence-7.md.identity.json': {
                'data': base64.b64encode(
                    json.dumps({**sealed, 'head': 'b' * 40}).encode()
                ).decode(),
            }}}, '7', claim, head, (), False),
            (invalid_head_record, '7', claim, invalid_head, (), False),
            ({**record, 'files': {**record['files'], 'evidence-7.md.identity.json': {
                'data': base64.b64encode(
                    json.dumps({**sealed, 'sha256': 'b' * 64}).encode()
                ).decode(),
            }}}, '7', claim, head, (), False),
            ({**record, 'custody': {'7': {'producer': {**producer, 'host': 'sknana'}}}},
             '7', claim, head, (), False),
            ({**record, 'custody': {'7': {'producer': {**producer, 'run': 'prep2.runB'}}}},
             '7', claim, head, (), False),
            ({**record, 'custody': {'7': {'producer': {**producer, 'head': 'b' * 40}}}},
             '7', claim, head, (), False),
            ({**record, 'custody': {'7': {'producer': {**producer, 'completed': 9}}}},
             '7', claim, head, (), False),
            (record, '7', claim, head, ({**lease, 'host': 'sknana'},), False),
            (record, '7', claim, head, ({**lease, 'run': 'prep2.runB'},), False),
            (record, '7', claim, head,
             ({**lease, 'identity': {**identity, 'pid': 12}},), False),
            (record, '7', claim, head,
             ({**lease, 'identity': {**identity, 'boot': 'boot-b'}},), False),
            (record, '7', claim, head,
             ({**lease, 'identity': {**identity, 'created': 23}},), False),
        ]
        for candidate, pr, owner, candidate_head, leases, expected in cases:
            with self.subTest(expected=expected, candidate_head=candidate_head):
                self.assertIs(
                    sg.bound_evidence(candidate, pr, owner, candidate_head, leases),
                    expected,
                )

    def test_authority_code_binds_ordered_paths_and_bytes(self):
        import state_generation
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = {'state_generation.py': b'entry',
                     'state_generation_parts/__init__.py': b'init',
                     'state_generation_parts/policy.py': b'policy'}
            (root / 'state_generation_parts').mkdir()
            for name, data in files.items():
                (root / name).write_bytes(data)
            expected = hashlib.sha256()
            for name, data in files.items():
                expected.update(name.encode('utf-8'))
                expected.update(b'\0')
                expected.update(data)
            original_file = state_generation.__file__
            try:
                state_generation.__file__ = str(root / 'state_generation.py')
                self.assertEqual(sync_result.authority_code(), expected.hexdigest())
                baseline = sync_result.authority_code()
                for name in files:
                    target = root / name
                    saved = target.read_bytes()
                    target.write_bytes(saved + b'changed')
                    self.assertNotEqual(sync_result.authority_code(), baseline)
                    target.write_bytes(saved)
            finally:
                state_generation.__file__ = original_file

    def test_changed_package_refuses_with_exact_message(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'codex-tasks').mkdir()
            (root / 'codex-tasks/.ap3-current.json').write_text('{"generation":"g"}')
            state = root / 'project/state'
            state.mkdir(parents=True)
            manifest = {'code_generation': 'g', 'authority_code': 'wrong'}
            with self.assertRaisesRegex(ValueError,
                    '^state_generation.py authority code mismatch: worker rules differ from central$'):
                sync_result.check_exact_code(state, manifest, 'g')

    def test_fixture_installs_package_and_entry_imports(self):
        with tempfile.TemporaryDirectory() as temp:
            c2_fixture_runtime.install(temp)
            self.assertTrue((Path(temp) / 'state_generation_parts/policy.py').is_file())
            result = subprocess.run([sys.executable, '-B', '-c',
                                     'import state_generation; print(state_generation.selected("ok"))'],
                                    cwd=temp, env={k: v for k, v in os.environ.items() if k != 'PYTHONPATH'},
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, 'True\n', ''))

    def test_cli_matches_golden_output_and_refusals(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fixture = root / 'sup'
            c2_fixture_runtime.install(fixture)
            state = root / 'state'
            state.mkdir()
            result = subprocess.run(
                [sys.executable, '-B', str(fixture / 'state_generation.py'),
                 'revision', str(state), '7'],
                cwd=root,
                env={key: value for key, value in os.environ.items() if key != 'PYTHONPATH'},
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(
                (result.returncode, result.stdout, result.stderr),
                (0, '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a\n', ''),
            )
            result = subprocess.run(
                [sys.executable, '-B', str(fixture / 'state_generation.py'),
                 'revision', str(state)],
                cwd=root,
                env={key: value for key, value in os.environ.items() if key != 'PYTHONPATH'},
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stderr.splitlines()[-1],
                             'IndexError: list index out of range')

    def test_extraction_receipt_verifies(self):
        self.assertEqual(verify(ROOT, 'sup/state_generation.py',
                                'sup/state_generation_parts/extraction.json'), 12)


if __name__ == '__main__':
    unittest.main()
