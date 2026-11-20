"""Shape validation regressions for sealed isolation evidence."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from isolation_audit import access_events, seal, verify, verify_commands
from isolation_audit_shapes import config as validate_config, proxy_row, receipt_shape
from sup.tests.test_isolation import fixture_config


class IsolationAuditEvidenceShapeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.config = fixture_config(self.root)

    def test_config_mount_shapes_are_validated_before_policy_calls(self):
        mutations = [
            ({'skeleton_dirs': None}, 'invalid sandbox configuration mounts'),
            ({'mounts': None}, 'invalid sandbox configuration mounts'),
            ({'mounts': [None]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'bind', 'target': '/x'}]}, 'invalid sandbox configuration mounts'),
            ({'mounts': [{'kind': 'tmpfs'}]}, 'invalid sandbox configuration mounts'),
        ]
        for change, message in mutations:
            config = dict(self.config); config.update(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message): validate_config(config)

    def test_config_login_shape_is_validated_before_visible(self):
        for value in (None, ['ok', 1]):
            config = dict(self.config, login=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'invalid sandbox configuration login'):
                validate_config(config)

    def test_config_cwd_shapes_are_validated_before_cwd_evidence(self):
        for key, value in (('cwd', None), ('cwd', None), ('trace_initial_cwd', 1)):
            config = dict(self.config); config[key] = value
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'invalid sandbox configuration cwd'):
                validate_config(config)
        config = dict(self.config); del config['cwd']
        with self.assertRaisesRegex(ValueError, 'invalid sandbox configuration cwd'): validate_config(config)

    def test_config_executable_object_values_have_string_paths(self):
        for value in (None, {'/x': None}, {'/x': {}}, {'/x': {'path': 2}}):
            config = dict(self.config, executable_objects=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'invalid executable object configuration'):
                validate_config(config)
        (self.root / 'executable-objects.json').write_text('[]')
        with self.assertRaisesRegex(ValueError, 'invalid executable object evidence'):
            access_events(self.root, self.config, 'prove')

    def test_database_capability_mount_targets_are_validated(self):
        validate_config({**self.config})
        for value in (None, [], {'mounts': None}, {'mounts': [None]}, {'mounts': [{}]}, {'mounts': [{'target': 3}]}):
            config = dict(self.config, database_capability=value)
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'invalid database capability configuration'):
                validate_config(config)

    def test_proof_unchanged_elements_are_strings(self):
        (self.root / 'executable-objects.json').write_text('{"version":1,"unchanged":[1]}')
        with self.assertRaisesRegex(ValueError, 'invalid executable object unchanged paths'):
            access_events(self.root, self.config, 'prove')

    def test_receipt_required_keys_are_validated(self):
        valid = dict(launcher_complete=True, exit_code=0, mode='prove', config_hash='a'*64,
                     run_id='run', files={})
        for key in valid:
            receipt = dict(valid); del receipt[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'missing required field'):
                receipt_shape(receipt)
        for key, value in (('files', []), ('files', {'x': 'bad'}), ('exit_code', True), ('launcher_complete', 1)):
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, 'invalid receipt evidence'):
                receipt_shape(dict(valid, **{key: value}))

    def test_commands_key_is_checked_before_rows_are_read(self):
        path = self.root / 'commands.json'; path.write_text('{"version":1}')
        with self.assertRaisesRegex(ValueError, 'command evidence missing commands'):
            verify_commands(path)

    def test_proxy_required_keys_are_validated(self):
        valid = dict(event='start', seq=1, ok=True, run_id='r', config_hash='h')
        for key in valid:
            row = dict(valid); del row[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'missing required field'):
                proxy_row(row)

    def test_json_recursion_becomes_value_error(self):
        (self.root / 'config.json').write_text('[' * 100000 + '0' + ']' * 100000)
        (self.root / 'receipt.json').write_text(json.dumps(dict(launcher_complete=True, exit_code=0,
            mode='prove', config_hash='x', run_id='r', files={})))
        with self.assertRaisesRegex(ValueError, 'JSON evidence nesting limit exceeded'):
            verify(self.root)

    def test_null_mcp_tools_is_rejected(self):
        path = self.root / 'commands.json'
        path.write_text(json.dumps(dict(version=1, agent_failed=False, commands=[], mcp_tools=None)))
        with self.assertRaisesRegex(ValueError, 'invalid MCP result evidence'): verify_commands(path)

    def test_wrong_root_access_log_uses_existing_derived_mismatch(self):
        (self.root / 'trace.123').write_text('1.000 openat(AT_FDCWD, "/run/iso-agent-start", O_RDONLY) = 3</run/iso-agent-start>\n2.000 +++ exited with 0 +++\n')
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
