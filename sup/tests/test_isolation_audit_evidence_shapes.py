"""Shape validation regressions through the isolation audit entry points."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import isolation_audit
from isolation_audit import access_events, seal, verify, verify_commands
from isolation_policy import digest
from sup.tests.test_isolation import EvidenceTests, fixture_config
from sup.tests.test_plan_enforcement import PN, SUP


class IsolationAuditEvidenceShapeTests(unittest.TestCase):
    def test_legacy_receipt_covers_extracted_isolation_audit_shapes(self):
        declared={p.relative_to(PN.PILOT).as_posix() if p.is_relative_to(PN.PILOT)
                  else p.relative_to(SUP.parent).as_posix() for p in PN.RECEIPT_FILES}
        actual={p.relative_to(SUP.parent).as_posix()
                for p in (SUP/'isolation_audit_parts').glob('*.py')}
        self.assertTrue(actual<=declared)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)

    def valid_evidence(self):
        fixture = EvidenceTests('test_complete_run_verifies')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        return fixture

    def assert_access_config_refused(self, config, message):
        with self.assertRaisesRegex(ValueError, message):
            access_events(self.root, config, 'prove')

    def test_valid_sealed_evidence_verifies_with_terminal_only_ok(self):
        fixture = self.valid_evidence()
        rows = [json.loads(line) for line in (fixture.root / 'proxy.jsonl').read_text().splitlines()]
        self.assertNotIn('ok', rows[0])
        self.assertIs(rows[-1]['ok'], True)
        self.assertEqual(verify(fixture.root)['run_id'], 'test-run')
        rows[0]['ok'] = 'ignored on non-terminal rows'
        (fixture.root / 'proxy.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        fixture.reseal()
        self.assertEqual(verify(fixture.root)['run_id'], 'test-run')

    def test_verify_validates_config_once_per_boundary_not_per_event(self):
        fixture = self.valid_evidence()
        accesses = json.loads((fixture.root / 'access.json').read_text())
        self.assertGreaterEqual(len(accesses), 3)
        original = isolation_audit.validate_config
        calls = []

        def counted(*args, **kwargs):
            calls.append((args, kwargs))
            return original(*args, **kwargs)

        with patch.object(isolation_audit, 'validate_config', side_effect=counted):
            self.assertEqual(verify(fixture.root)['run_id'], 'test-run')
        self.assertEqual(len(calls), 2)  # verify boundary and access_events boundary

    def test_config_mount_shapes_are_validated_before_policy_calls(self):
        mutations = [
            ({'skeleton_dirs': None}, 'invalid sandbox configuration mounts'),
            ({'skeleton_dirs': [3]}, 'invalid sandbox configuration mounts'),
            ({'mounts': None}, 'invalid sandbox configuration mounts'),
            ({'mounts': [None]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'bind', 'target': '/x'}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'tmpfs'}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'target': '/x'}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'tmpfs', 'target': 3}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 3, 'target': '/x'}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'bind', 'target': '/x', 'source': 3}]}, 'invalid sandbox configuration mounts'),
        ]
        for change, message in mutations:
            config = dict(self.config); config.update(change)
            with self.subTest(change=change), \
                    patch.object(isolation_audit, 'visible') as visible, \
                    patch.object(isolation_audit, 'setup_target') as setup_target, \
                    patch('executable_evidence.cwd_evidence') as cwd_evidence:
                self.assert_access_config_refused(config, message)
                visible.assert_not_called()
                setup_target.assert_not_called()
                cwd_evidence.assert_not_called()

    def test_config_login_shape_is_validated_before_visible(self):
        for value in (None, ['ok', 1], 3):
            config = dict(self.config, login=value)
            with self.subTest(value=value), patch.object(isolation_audit, 'visible') as visible:
                self.assert_access_config_refused(config, 'invalid sandbox configuration login')
                visible.assert_not_called()
        config = dict(self.config); del config['login']
        (self.root / 'trace.1').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 +++ exited with 0 +++\n')
        with patch.object(isolation_audit, 'visible') as visible:
            self.assert_access_config_refused(config, 'invalid sandbox configuration login')
            visible.assert_not_called()

    def test_config_cwd_shapes_are_validated_before_cwd_evidence(self):
        for key, value in (('cwd', None), ('cwd', 3), ('trace_initial_cwd', 1)):
            config = dict(self.config); config[key] = value
            with self.subTest(key=key, value=value), patch('executable_evidence.cwd_evidence') as cwd_evidence:
                self.assert_access_config_refused(config, 'invalid sandbox configuration cwd')
                cwd_evidence.assert_not_called()
        config = dict(self.config); del config['cwd']
        (self.root / 'trace.1').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 execve("relative-tool", ["relative-tool"], 0x1) = 0\n'
            '3.000 +++ exited with 0 +++\n')
        with patch('executable_evidence.cwd_evidence') as cwd_evidence:
            self.assert_access_config_refused(config, 'invalid sandbox configuration cwd')
            cwd_evidence.assert_not_called()

    def test_config_executable_object_values_have_string_paths(self):
        for value in (None, {'/x': None}, {'/x': {}}, {'/x': {'path': 2}}):
            config = dict(self.config, executable_objects=value)
            with self.subTest(value=value), patch('executable_evidence.cwd_evidence') as cwd_evidence:
                self.assert_access_config_refused(config, 'invalid executable object configuration')
                cwd_evidence.assert_not_called()
        (self.root / 'executable-objects.json').write_text('[]')
        with self.assertRaisesRegex(ValueError, 'invalid executable object evidence'):
            access_events(self.root, self.config, 'prove')

    def test_database_capability_mount_targets_are_validated(self):
        access_events(self.root, dict(self.config), 'prove')
        for value in (None, [], {'mounts': None}, {'mounts': [None]}, {'mounts': [{}]},
                      {'mounts': [{'target': 3}]}):
            config = dict(self.config, database_capability=value)
            with self.subTest(value=value):
                self.assert_access_config_refused(config, 'invalid database capability configuration')

    def test_proof_unchanged_elements_are_strings(self):
        (self.root / 'executable-objects.json').write_text('{"version":1,"unchanged":[1]}')
        with self.assertRaisesRegex(ValueError, 'invalid executable object unchanged paths'):
            access_events(self.root, self.config, 'prove')

    def test_receipt_required_keys_are_validated(self):
        fixture = self.valid_evidence()
        original = json.loads((fixture.root / 'receipt.json').read_text())
        for key in ('launcher_complete', 'exit_code', 'mode', 'config_hash', 'run_id', 'files'):
            receipt = dict(original); del receipt[key]
            (fixture.root / 'receipt.json').write_text(json.dumps(receipt))
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'missing required field'):
                verify(fixture.root)
        for key, value in (('files', []), ('files', {'x': 'bad'}), ('exit_code', True),
                           ('launcher_complete', 1)):
            (fixture.root / 'receipt.json').write_text(json.dumps(dict(original, **{key: value})))
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'invalid receipt evidence'):
                verify(fixture.root)

    def test_commands_key_is_checked_before_rows_are_read(self):
        path = self.root / 'commands.json'; path.write_text('{"version":1}')
        with self.assertRaisesRegex(ValueError, 'command evidence missing commands'):
            verify_commands(path)

    def test_proxy_required_keys_are_validated(self):
        fixture = self.valid_evidence()
        original = [json.loads(line) for line in (fixture.root / 'proxy.jsonl').read_text().splitlines()]
        for index, key in ((0, 'event'), (0, 'seq'), (0, 'run_id'), (0, 'config_hash')):
            rows = [dict(row) for row in original]
            del rows[index][key]
            (fixture.root / 'proxy.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
            seal(fixture.root, fixture.config, 'test-run', 'prove', 0, True)
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'invalid proxy evidence: missing required field'):
                verify(fixture.root)

    def test_only_terminal_proxy_row_requires_boolean_ok(self):
        fixture = self.valid_evidence()
        rows = [json.loads(line) for line in (fixture.root / 'proxy.jsonl').read_text().splitlines()]
        rows[-1].pop('ok')
        (fixture.root / 'proxy.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        seal(fixture.root, fixture.config, 'test-run', 'prove', 0, True)
        with self.assertRaisesRegex(ValueError, 'proxy log is incomplete'):
            verify(fixture.root)
        rows[-1]['ok'] = 'yes'
        (fixture.root / 'proxy.jsonl').write_text(''.join(json.dumps(row) + '\n' for row in rows))
        seal(fixture.root, fixture.config, 'test-run', 'prove', 0, True)
        with self.assertRaisesRegex(ValueError, 'proxy log is incomplete'):
            verify(fixture.root)

    def test_verify_validates_config_before_access_events(self):
        fixture = self.valid_evidence()
        config = dict(fixture.config, skeleton_dirs=None)
        (fixture.root / 'config.json').write_text(json.dumps(config))
        (fixture.root / 'access.json').write_text('[]')
        seal(fixture.root, config, 'test-run', 'prove', 0, True)
        with patch.object(isolation_audit, 'access_events', return_value=([], True)) as access:
            with self.assertRaisesRegex(ValueError, 'invalid sandbox configuration mounts'):
                verify(fixture.root)
            access.assert_not_called()

    def test_json_recursion_becomes_value_error(self):
        fixture = self.valid_evidence()
        (fixture.root / 'config.json').write_text('[' * 100000 + '0' + ']' * 100000)
        with self.assertRaisesRegex(ValueError, 'JSON evidence nesting limit exceeded'):
            verify(fixture.root)

    def test_null_mcp_tools_is_rejected(self):
        path = self.root / 'commands.json'
        path.write_text(json.dumps(dict(version=1, agent_failed=False, commands=[], mcp_tools=None)))
        with self.assertRaisesRegex(ValueError, 'invalid MCP result evidence'):
            verify_commands(path)

    def test_wrong_root_access_log_uses_existing_derived_mismatch(self):
        (self.root / 'trace.123').write_text(
            '1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n'
            '2.000 +++ exited with 0 +++\n')
        (self.root / 'config.json').write_text(json.dumps(self.config))
        (self.root / 'commands.json').write_text(json.dumps(dict(version=1, agent_failed=False, commands=[])))
        (self.root / 'proxy.jsonl').write_text('')
        events, complete = access_events(self.root, self.config, 'prove')
        (self.root / 'access.json').write_text('{}')
        seal(self.root, self.config, 'run', 'prove', 0, complete)
        with self.assertRaisesRegex(ValueError, '^derived access log differs from raw syscalls$'):
            verify(self.root)


if __name__ == '__main__':
    unittest.main()
