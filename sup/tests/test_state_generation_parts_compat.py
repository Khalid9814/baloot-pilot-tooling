import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
            'two_way': [
                ("evidence-7.md", True),
                ("last-block-2", True),
                ("fixcount-3", True),
                ("repair-notes-7.md", True),
                ("repair-notes-.md", False),
                ("repair-notes-7.md.bak", False),
                ("x", False),
            ],
            'central_epoch': [
                ("pr-lifecycle-7.json", True),
                ("nochange-count-2", True),
                ("pr-lifecycle-.json", False),
                ("nochange-count-", False),
                ("pr-lifecycle-7xjson", False),
                ("pr-lifecycle-7.json.bak", False),
                ("x", False),
            ],
            'central_replica': [
                ("counter-projections/7.json", True),
                ("counter-projections/0.json", False),
                ("pr-lifecycle-7.json", True),
                ("nochange-count-2", True),
                ("guidance-7.md", True),
                ("guidance-used-7-a.md", True),
                ("guidance-used-7-a-b.md", True),
                ("lastclaim-7", True),
                ("guidance-.md", False),
                ("guidance-used--a.md", False),
                ("lastclaim-", False),
                ("counter-projections/7.json.bak", False),
                ("guidance-7.md.bak", False),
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
                ("nested/load-level/state.json", True),
                ("focus-only.txt", False),
                ("no-light-gate-codes", False),
                ("decision-generation.json", False),
                ("decision-current.json", False),
                ("claims/x", False),
                ("merged/y", False),
                ("working-7/file", False),
                ("focus-only.txt/x", False),
            ],
            'sha': [(b"abc", hashlib.sha256(b"abc").hexdigest())],
            'evidence_pr': [
                ("evidence-42.md", "42"),
                ("evidence-42.md.identity.json", "42"),
                ("evidence-.md", None),
                ("evidence-42.md.backup", None),
                ("evidence-x.md", None),
            ],
            'evidence_names': [("42", ("evidence-42.md", "evidence-42.md.identity.json"))],
            'revision': [
                ({}, '44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a'),
                ({'z': {'sha256': 'zzz'},
                  'counter-projections/0.json': {'sha256': 'zero'},
                  'counter-projections/7.json': {'sha256': 'counter'},
                  'counter-projections/7.json.bak': {'sha256': 'suffix'},
                  'a': {'sha256': 'aaa'}},
                 'dc5a484b3732ec8fd241c4efdf7ec7c9fdf3aae316e941db173ac441fd5fe448'),
            ],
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
                ("owner-grants/continue-42-" + "z" * 64 + ".json", "42", False),
                ("evidence-421.md", "42", False),
                ("evidence-42.md.bak", "42", False),
                ("counter-projections/43.json", "42", False),
                ("random", "42", False),
            ],
            'terminal_authority': [({'files': {}, 'authority': {}}, None, set())],
            'pr_revision': [],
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
        lease = base64.b64encode(b'{"task_code":"task-a","pr":7}').decode()
        terminal = 'task-terminal/task-a.json'
        lease_name = 'task-leases/task-a.json'
        terminal_record = {'files': {terminal: {'data': 'e30='}}, 'authority': {}}
        terminal_record['files'][lease_name] = {'data': lease}
        cases = [
            (terminal_record, 7, {terminal, lease_name}),
            (terminal_record, '7', {terminal, lease_name}),
            (terminal_record, 8, set()),
            (terminal_record, None, {terminal, lease_name}),
            ({'files': {terminal: {'data': 'e30='}}, 'authority': {}}, 7, set()),
            ({'files': {}, 'authority': {terminal: {'data': 'e30='},
                                        lease_name: {'data': lease}}},
             7, {terminal, lease_name}),
            ({'files': {terminal + '.bak': {'data': 'e30='}, lease_name: {'data': lease}},
              'authority': {}}, 7, set()),
        ]
        for record, pr, expected in cases:
            with self.subTest(terminal_authority_pr=pr, files=tuple(record['files'])):
                self.assertEqual(sg.terminal_authority(record, pr), expected)
        for bad_pr in (0, -1, True, '7'):
            bad_lease = base64.b64encode(
                json.dumps({'task_code': 'task-a', 'pr': bad_pr}).encode()
            ).decode()
            record = {'files': {terminal: {'data': 'e30='},
                                lease_name: {'data': bad_lease}}}
            with self.subTest(terminal_authority_bad_pr=bad_pr):
                with self.assertRaisesRegex(
                    ValueError,
                    '^invalid terminal task PR binding$',
                ):
                    sg.terminal_authority(record, 7)
        for malformed, expected_error in (
            ([], ValueError),
            ({'task_code': 'wrong', 'pr': 7}, ValueError),
            ({'task_code': 'task-a', 'pr': None}, None),
        ):
            bad_lease = base64.b64encode(json.dumps(malformed).encode()).decode()
            record = {'files': {terminal: {'data': 'e30='},
                                lease_name: {'data': bad_lease}}}
            with self.subTest(terminal_authority_row=malformed):
                if expected_error is None:
                    self.assertEqual(sg.terminal_authority(record, None), set())
                else:
                    with self.assertRaises(expected_error):
                        sg.terminal_authority(record, 7)
        leading_hyphen = 'task-terminal/-task.json'
        malformed_name = {
            'files': {
                leading_hyphen: {'data': 'e30='},
                'task-leases/-task.json': {'data': lease},
            },
        }
        self.assertEqual(sg.terminal_authority(malformed_name, 7), set())
        invalid_lease = lease + '!'
        invalid_base64 = {
            'files': {
                terminal: {'data': 'e30='},
                lease_name: {'data': invalid_lease},
            },
        }
        with self.assertRaises(ValueError):
            sg.terminal_authority(invalid_base64, 7)
        self.assertEqual(sg.terminal_authority(terminal_record), {terminal, lease_name})

        revision_record = {
            'files': {
                'evidence-7.md': {'sha256': 'aaa'},
                terminal: {'sha256': 'term', 'data': 'e30='},
                lease_name: {'sha256': 'lease', 'data': lease},
                'evidence-8.md': {'sha256': 'other'},
                'task-terminal/task-b.json': {
                    'sha256': 'term-b',
                    'data': 'e30=',
                },
                'task-leases/task-b.json': {
                    'sha256': 'lease-b',
                    'data': base64.b64encode(
                        b'{"task_code":"task-b","pr":8}'
                    ).decode(),
                },
            },
            'authority': {'fix-round-limit': {'sha256': 'bbb'}},
        }
        self.assertEqual(
            sg.pr_revision(revision_record, 7),
            '9fc443c81afa36819efae79412059ea272b50a4057b526d6084ef2322da7436c',
        )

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
        self.assertIs(sg.bound_evidence(record, '7', claim, head), True)
        self.assertIs(
            sg._state_policy.bound_evidence(sg.__dict__, record, '7', claim, head),
            True,
        )
        boundary_record = {
            **record,
            'custody': {
                '7': {'producer': {**producer, 'completed': claim['since']}},
            },
        }
        self.assertIs(
            sg.bound_evidence(boundary_record, '7', claim, head, (lease,)),
            True,
        )
        invalid_raw = {
            **record,
            'files': {
                **record['files'],
                'evidence-7.md': {'data': base64.b64encode(raw).decode() + '!'},
            },
        }
        invalid_sealed = {
            **record,
            'files': {
                **record['files'],
                'evidence-7.md.identity.json': {
                    'data': record['files']['evidence-7.md.identity.json']['data'] + '!',
                },
            },
        }
        for candidate in (invalid_raw, invalid_sealed):
            with self.subTest(bound_invalid_base64=candidate):
                self.assertIs(
                    sg.bound_evidence(candidate, '7', claim, head, (lease,)),
                    False,
                )
        two_leases = (lease, {**lease, 'run': 'other.run'})
        self.assertIs(
            sg.bound_evidence(record, '7', claim, head, two_leases),
            False,
        )
        missing_identity = {**lease}
        del missing_identity['identity']
        exception_cases = [
            ({'files': {'evidence-7.md': {'data': '!'}}}, ()),
            ({'files': {}}, ()),
            ({'files': {'evidence-7.md': {'data': 3}}}, ()),
            (record, (None,)),
        ]
        for candidate, leases in exception_cases:
            with self.subTest(bound_exception_input=candidate):
                self.assertIs(
                    sg.bound_evidence(candidate, '7', claim, head, leases),
                    False,
                )
        self.assertIs(
            sg.bound_evidence(record, '7', claim, head, (missing_identity,)),
            False,
        )
        none_identity_claim = {**claim, 'identity': {'pid': None, 'boot': None, 'created': None}}
        self.assertIs(
            sg.bound_evidence(
                record,
                '7',
                none_identity_claim,
                head,
                (missing_identity,),
            ),
            True,
        )

    def test_pr_revision_wrapper_forwards_integer_pr(self):
        expected = object()
        record = {'files': {}, 'authority': {}}
        with patch.object(sg._state_policy, 'pr_revision', return_value=expected) as moved:
            self.assertIs(sg.pr_revision(record, 7), expected)
        moved.assert_called_once_with(sg.__dict__, record, 7)

    def test_authoritative_patterns_escape_pr_and_require_full_matches(self):
        rows = [
            ('counter-projections/7.json', '7', True),
            ('counter-projections/7.json.bak', '7', False),
            ('counter-projections/7.1.json', '7.1', True),
            ('counter-projections/7x1.json', '7.1', False),
            ('evidence-7x1.md', '7.1', False),
            ('owner-grants/continue-7.1-' + 'a' * 64 + '.json', '7.1', True),
            ('owner-grants/continue-7x1-' + 'a' * 64 + '.json', '7.1', False),
            ('owner-grants/scope-7-' + 'a' * 64 + '.json.bak', '7', False),
        ]
        for name, pr, expected in rows:
            with self.subTest(authoritative_name=name, pr=pr):
                self.assertIs(sg.authoritative(name, pr), expected)

    def test_authority_code_binds_ordered_paths_and_bytes(self):
        import state_generation
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            files = {'state_generation.py': b'entry',
                     'state_generation_parts/__init__.py': b'init',
                     'state_generation_parts/custody.py': b'custody',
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
                future = root / 'state_generation_parts/future.py'
                future.write_bytes(b'future')
                self.assertNotEqual(sync_result.authority_code(), baseline)
                future.unlink()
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
            package = root / 'state_generation_parts'
            package.mkdir()
            (root / 'state_generation.py').write_bytes(b'entry')
            (package / '__init__.py').write_bytes(b'init')
            (package / 'custody.py').write_bytes(b'custody')
            policy = package / 'policy.py'
            policy.write_bytes(b'policy')
            original_file = sg.__file__
            try:
                sg.__file__ = str(root / 'state_generation.py')
                manifest = {
                    'code_generation': 'g',
                    'authority_code': sync_result.authority_code(),
                }
                self.assertEqual(manifest['authority_code'], sync_result.authority_code())
                sync_result.check_exact_code(state, manifest, 'g')
                policy.write_bytes(b'policY')
                with self.assertRaisesRegex(
                    ValueError,
                    '^state_generation.py authority code mismatch: '
                    'worker rules differ from central$',
                ):
                    sync_result.check_exact_code(state, manifest, 'g')
            finally:
                sg.__file__ = original_file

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
