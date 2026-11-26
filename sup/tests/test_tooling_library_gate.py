# LIBRARY_ADMISSION: spec load | Python 3.12 stdlib importlib.util | spec_from_file_location |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: module load | Python 3.12 stdlib importlib.util | module_from_spec |
#   Python 3.12 Library Reference, importlib.util, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: fixtures | Python 3.12 stdlib json, os | dumps, environ |
#   Python 3.12 Library Reference, os, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: test paths | Python 3.12 stdlib pathlib | Path |
#   Python 3.12 Library Reference, pathlib, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: test temp dirs | Python 3.12 stdlib tempfile | TemporaryDirectory |
#   Python 3.12 Library Reference, tempfile, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: test processes | Python 3.12 stdlib subprocess, sys | run, PIPE, executable |
#   Python 3.12 Library Reference, subprocess, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
# LIBRARY_ADMISSION: assertions | Python 3.12 stdlib unittest | TestCase, subTest, mock.patch |
#   Python 3.12 Library Reference, unittest, checked 2026-11-26 |
#   sup/tests/test_tooling_library_gate.py |
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    'library_gate', ROOT / 'sup' / 'engine' / 'library_gate.py')
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)


def issue(rows, heading='Required libraries'):
    return f"## {heading}\n\n| need | library@version | exact API the writer must call | calling file |\n" \
        '|---|---|---|---|\n' + '\n'.join('| ' + ' | '.join(row) + ' |' for row in rows)


class LibraryGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.root, check=True,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    def commit(self, files):
        for name, data in files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(data, encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        return self.git('rev-parse', 'HEAD').decode().strip()

    def changed(self, paths):
        path = self.root / 'changed.z'
        path.write_bytes(b'\0'.join(item.encode() for item in paths) + b'\0')
        return path

    def check_import(self, base, changed):
        tree = self.git('write-tree').decode().strip()
        return GATE.check_imports(self.root, base, tree, changed)

    def test_shell_admission_script_entry_runs_every_action_argv(self):
        script = ROOT / 'sup' / 'engine' / 'tooling_admission.py'
        result = subprocess.run(
            [sys.executable, '-I', '-B', str(script), 'schema'],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Sole no-generic-logic row', result.stdout)

    def test_publication_gate_rejects_new_unknown_import(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import totally_unknown_package\n'})
        with self.assertRaisesRegex(ValueError, 'DEPENDENCY_REQUEST'):
            self.check_import(base, self.changed(['module.py']))

    def test_unadmitted_package_refuses(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import fake_distribution\n'})
        with self.assertRaisesRegex(ValueError, 'unapproved import'):
            self.check_import(base, self.changed(['module.py']))

    def test_admitted_import_alias_is_accepted(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'import markdown_it\n'})
        self.check_import(base, self.changed(['module.py']))

    def test_existing_unapproved_import_is_not_new(self):
        base = self.commit({'module.py': 'import unknown_legacy\n'})
        self.commit({'module.py': 'import unknown_legacy\nvalue = 2\n'})
        self.check_import(base, self.changed(['module.py']))

    def test_import_gate_reads_frozen_git_objects(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n'})
        (self.root / 'module.py').write_text('import unsafe_mutable_worktree\n')
        self.check_import(base, self.changed(['module.py']))

    def test_import_gate_requires_python_312(self):
        base = self.commit({'module.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n'})
        with mock.patch.object(GATE.sys, 'version_info', (3, 13, 0)):
            with self.assertRaisesRegex(ValueError, 'requires Python 3.12'):
                self.check_import(base, self.changed(['module.py']))

    def test_unknown_import_is_dependency_request(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'import absent_internal\n'})
        with self.assertRaisesRegex(ValueError, 'DEPENDENCY_REQUEST'):
            self.check_import(base, self.changed(['module.py']))

    def test_first_party_module_path_must_exist_in_checked_tree(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'import local_missing\n'})
        with self.assertRaisesRegex(ValueError, 'unapproved import'):
            self.check_import(base, self.changed(['module.py']))

    def test_sibling_directory_import_of_existing_module_is_first_party(self):
        base = self.commit({'sup/author_selfcheck.py': ''})
        self.commit({'sup/author_selfcheck.py': 'import nochange_preflight\n',
                     'sup/nochange_preflight.py': 'value = 1\n'})
        self.check_import(base, self.changed(['sup/author_selfcheck.py']))

    def test_namespace_package_importfrom_members_are_first_party(self):
        base = self.commit({'sup/tests/check.py': ''})
        self.commit({
            'sup/tests/check.py': (
                'from sup.engine import diff_size\n'
                'from sup import lesson_index\n'),
            'sup/engine/diff_size.py': 'value = 1\n',
            'sup/lesson_index.py': 'value = 1\n',
        })
        self.check_import(base, self.changed(['sup/tests/check.py']))

    def test_namespace_package_unknown_member_and_module_refuse(self):
        base = self.commit({'sup/engine/existing.py': 'value = 1\n',
                            'sup/tests/check.py': ''})
        cases = [
            ('from sup.engine import missing_member\n', 'sup.engine.missing_member'),
            ('import sup.engine.missing_module\n', 'sup.engine.missing_module'),
        ]
        for source, unknown in cases:
            with self.subTest(unknown=unknown):
                self.commit({'sup/tests/check.py': source,
                             'sup/engine/existing.py': 'value = 1\n'})
                with self.assertRaisesRegex(ValueError, 'unapproved import'):
                    self.check_import(base, self.changed(['sup/tests/check.py']))

    def test_sup_rooted_import_from_tests_is_first_party(self):
        base = self.commit({'sup/tests/check.py': ''})
        self.commit({'sup/tests/check.py': 'import existing_helper\n',
                     'sup/existing_helper.py': 'value = 1\n'})
        self.check_import(base, self.changed(['sup/tests/check.py']))

    def test_import_gate_git_argv_is_hardened(self):
        shell = (ROOT / 'sup' / 'engine' / 'tooling-pilot.sh').read_text()
        calls = [line for line in shell.splitlines() if 'admission required-imports ' in line]
        self.assertEqual(len(calls), 1, calls)
        self.assertIn('"$CHANGED_FILE"', calls[0])
        prefix = GATE.GIT_PREFIX
        self.assertEqual(prefix, ['git', '-c', 'core.hooksPath=/dev/null', '-c',
                                  'core.fsmonitor=false', '-c', 'core.untrackedCache=false',
                                  '-c', 'commit.gpgsign=false'])
        base = self.commit({'module.py': 'value = 1\n', 'other.py': 'value = 1\n'})
        self.commit({'module.py': 'import sys\n',
                     'other.py': 'import unknown_outside_changed_file\n'})
        changed = self.changed(['module.py'])
        tree = self.git('write-tree').decode().strip()
        original = subprocess.run
        calls = []

        def checked_run(argv, **kwargs):
            calls.append((argv, kwargs.get('env', {})))
            return original(argv, **kwargs)

        with mock.patch.object(GATE.subprocess, 'run', side_effect=checked_run):
            GATE.check_imports(self.root, base, tree, changed)
        self.assertTrue(calls)
        for argv, env in calls:
            with self.subTest(argv=argv):
                self.assertEqual(argv[:len(prefix)], prefix)
                self.assertEqual(env.get('GIT_NO_REPLACE_OBJECTS'), '1')
        selected = self.changed(['module.py'])
        GATE.check_imports(self.root, base, tree, selected)

    def test_new_unresolved_relative_import_refuses(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'from . import helper\n'})
        with self.assertRaisesRegex(ValueError, 'unresolved relative import'):
            self.check_import(base, self.changed(['module.py']))

    def test_relative_import_from_notification_transport_is_first_party(self):
        source = 'from .notification_delivery import read, save, sha, MAX_BYTES\n'
        base = self.commit({'sup/watchdog_parts/notification_transport.py': ''})
        self.commit({
            'sup/watchdog_parts/notification_transport.py': source,
            'sup/watchdog_parts/notification_delivery.py': (
                'MAX_BYTES = 1\n'
                'def read():\n    pass\n'
                'def save():\n    pass\n'
                'def sha():\n    pass\n'),
        })
        self.check_import(base, self.changed(['sup/watchdog_parts/notification_transport.py']))

    def test_relative_import_from_package_accepts_sibling_submodule(self):
        base = self.commit({'pkg/__init__.py': '', 'pkg/source.py': ''})
        self.commit({
            'pkg/__init__.py': '',
            'pkg/source.py': 'from . import sibling\n',
            'pkg/sibling.py': 'value = 1\n',
        })
        self.check_import(base, self.changed(['pkg/source.py']))

    def test_relative_import_can_resolve_at_repository_root(self):
        base = self.commit({'a/b/source.py': ''})
        self.commit({
            'a/b/source.py': 'from ... import shared\n',
            'shared.py': 'value = 1\n',
        })
        self.check_import(base, self.changed(['a/b/source.py']))

    def test_relative_import_refuses_missing_module_member_and_overdeep_level(self):
        base = self.commit({
            'a/b/source.py': '',
            'a/b/mod.py': 'present = 1\n',
        })
        cases = (
            ('from .missing import x\n', 'a/b/source.py', 'unresolved relative import'),
            ('from .mod import missing_name\n', 'a/b/source.py', 'unresolved relative import'),
            ('from .... import x\n', 'a/b/source.py', 'relative import'),
        )
        for source, path, expected in cases:
            with self.subTest(source=source):
                self.commit({
                    'a/b/source.py': source,
                    'a/b/mod.py': 'present = 1\n',
                })
                with self.assertRaisesRegex(ValueError, expected):
                    self.check_import(base, self.changed([path]))

    def test_relative_import_refuses_overdeep_level_with_root_member_present(self):
        base = self.commit({
            'a/b/source.py': '',
            'shared.py': 'value = 1\n',
        })
        self.commit({
            'a/b/source.py': 'from .... import shared\n',
            'shared.py': 'value = 1\n',
        })
        with self.assertRaisesRegex(ValueError, 'relative import'):
            self.check_import(base, self.changed(['a/b/source.py']))

    def test_relative_import_refuses_missing_module_without_members(self):
        base = self.commit({'a/b/source.py': ''})
        self.commit({'a/b/source.py': 'from .missing import *\n'})
        with self.assertRaisesRegex(ValueError, 'unresolved relative import'):
            self.check_import(base, self.changed(['a/b/source.py']))

    def test_relative_import_refuses_function_and_class_local_names(self):
        base = self.commit({'pkg/source.py': '', 'pkg/m.py': ''})
        cases = (
            ('from .m import inner\n', 'inner'),
            ('from .m import attr\n', 'attr'),
        )
        module = (
            'def f():\n'
            '    inner = 1\n'
            'class C:\n'
            '    attr = 1\n')
        for source, name in cases:
            with self.subTest(name=name):
                self.commit({'pkg/source.py': source, 'pkg/m.py': module})
                with self.assertRaisesRegex(ValueError, 'unresolved relative import'):
                    self.check_import(base, self.changed(['pkg/source.py']))

    def test_import_gate_git_and_parse_errors_fail_closed(self):
        base = self.commit({'module.py': ''})
        self.commit({'module.py': 'def broken(:\n'})
        with self.assertRaisesRegex(ValueError, 'source parse failed'):
            self.check_import(base, self.changed(['module.py']))

    def test_added_python_file_has_empty_base_import_set(self):
        base = self.commit({'old.py': ''})
        self.commit({'old.py': '', 'new.py': 'import sys\n'})
        self.check_import(base, self.changed(['new.py']))

    def test_deleted_python_file_is_skipped(self):
        base = self.commit({'gone.py': 'import unknown_old\n'})
        (self.root / 'gone.py').unlink()
        self.git('add', '-u')
        self.git('commit', '-qm', 'delete')
        self.check_import(base, self.changed(['gone.py']))

    def enable_profile_gate(self, slot):
        profile = Path(slot.env['PILOT_PROFILE_DIR']) / 'testp.env'
        profile.write_text(profile.read_text() + 'PILOT_REQUIRE_REQUIRED_LIBRARIES=1\n')

    def run_new_issue(self, body, opt_in=True, **extra):
        from sup.tests.test_tooling_pilot import ToolingPilot

        slot = ToolingPilot()
        slot.setUp()
        self.addCleanup(slot.doCleanups)
        if opt_in:
            self.enable_profile_gate(slot)
        if extra.get('TEST_ACTION') == 'unsafe_import':
            codex = Path(slot.env['PATH'].split(':')[0]) / 'codex'
            text = codex.read_text()
            needle = '  allowed) echo a > a.txt ;;\n'
            replacement = "  unsafe_import) printf 'import totally_unknown_package\\n' > a.py ;;\n" + needle
            self.assertIn(needle, text)
            codex.write_text(text.replace(needle, replacement, 1))
        result = slot.run_slot(TEST_ISSUE='7', TEST_ISSUE_BODY=body, **extra)
        return slot, result

    def test_opted_profile_issue_gate_refuses_new_issue_before_writer(self):
        slot, result = self.run_new_issue('## Allowed files\n- `a.txt`\n')
        self.assertEqual(result.returncode, 1, result.stderr)
        calls = slot.calls_made()
        self.assertFalse(any(line.startswith('codex ') for line in calls), calls)
        self.assertFalse(any('workspace-write' in line for line in calls), calls)
        self.assertIn('issue library gate:', result.stderr + slot.log.read_text())

    def test_opted_profile_plan_gate_refuses_before_writer(self):
        body = ('## Allowed files\n- `a.txt`\n\n' +
                issue([['AST', 'ast (stdlib)', 'ast.parse', 'sup/engine/library_gate.py']]))
        slot, result = self.run_new_issue(body)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('plan library gate:', result.stderr + slot.log.read_text())
        calls = slot.calls_made()
        self.assertEqual(sum(line.startswith('codex ') for line in calls), 1, calls)
        self.assertFalse(any('workspace-write' in line for line in calls), calls)

    def test_opted_profile_import_gate_refuses_before_commit_or_publish(self):
        body = ('## Allowed files\n- `a.py`\n\n' +
                issue([['AST', 'ast (stdlib)', 'ast.parse', 'sup/engine/library_gate.py']]))
        plan = json.dumps({
            'files': ['a.py'],
            'approach': 'check the new import',
            'reuse': 'AST parsing',
            'tests': ['import gate'],
            'library_admission': [
                'AST | ast | ast.parse | Python 3.12 docs | sup/engine/library_gate.py',
            ],
        })
        slot, result = self.run_new_issue(body, TEST_PLAN=plan, TEST_ACTION='unsafe_import')
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn('import publication gate:', result.stderr + slot.log.read_text())
        calls = slot.calls_made()
        self.assertTrue(any('workspace-write' in line for line in calls), calls)
        self.assertFalse(any(line.startswith(('git push ', 'gh pr create ')) for line in calls), calls)

    def test_opted_profile_gate_refuses_repair_snapshot_before_writer(self):
        from sup.tests.test_tooling_needsfix_repair import NeedsFixRepair

        repair = NeedsFixRepair('test_repair_round_pushes_same_branch_and_completes_once')
        repair.setUp()
        self.addCleanup(repair.doCleanups)
        self.enable_profile_gate(repair)
        repair.snapshot = b'# Repair issue\n\n## Allowed files\n- `allowed.txt`\n'
        (repair.state / 'issues' / f'{repair.issue}.md').write_bytes(repair.snapshot)
        repair.write_record()
        result = repair.run_repair()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn('issue library gate:', result.stderr + repair.log.read_text())
        calls = repair.calls_made()
        self.assertFalse(any(line.startswith('codex ') for line in calls), calls)
        repair.assert_no_external_repair_mutations()

    def test_profile_without_opt_in_keeps_legacy_shell_fixture(self):
        slot, result = self.run_new_issue(
            '## Allowed files\n- `a.txt`\n',
            opt_in=False,
            TEST_ACTION='allowed',
        )
        self.assertEqual(result.returncode, 0, result.stderr + slot.log.read_text())
        self.assertTrue(any('--add-label pilot:prepared' in line for line in slot.calls_made()))

    def test_profile_without_opt_in_keeps_legacy_issue_fixtures(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'issue.md'
            path.write_text('## no table\n')
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(GATE.validate_issue(path), 0)

    def test_profile_loader_accepts_only_opt_in_value_one(self):
        spec = importlib.util.spec_from_file_location(
            'pilot_profile', ROOT / 'sup' / 'engine' / 'pilot_profile.py')
        profile = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(profile)
        base = ('PILOT_PROFILE_NAME=sample\nPILOT_PRODUCT_REPO=a/b\n'
                'PILOT_PRODUCT_DIR=/tmp\nPILOT_HOME=/tmp\n'
                'PILOT_STATE_DIR=/tmp\nPILOT_LOG_FILE=/tmp/log\n')
        self.assertEqual(profile.parse(base + 'PILOT_REQUIRE_REQUIRED_LIBRARIES=1\n', 'sample')
                         ['PILOT_REQUIRE_REQUIRED_LIBRARIES'], '1')
        with self.assertRaises(profile.ProfileError):
            profile.parse(base + 'PILOT_REQUIRE_REQUIRED_LIBRARIES=true\n', 'sample')

    def test_plan_admission_matches_need_provider_api_and_calling_file(self):
        row = ['AST', 'ast (stdlib)', 'ast.parse', 'sup/engine/library_gate.py']
        admission = ['AST | ast | ast.parse | Python 3.12 docs | sup/engine/library_gate.py']
        with tempfile.TemporaryDirectory() as temp:
            ip = Path(temp) / 'issue.md'
            pp = Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': admission}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
                for index in (0, 1, 2, 4):
                    changed = admission[0].split(' | ')
                    changed[index] += '_wrong'
                    pp.write_text(json.dumps({'library_admission': [' | '.join(changed)]}))
                    with self.subTest(field=index), self.assertRaisesRegex(
                            ValueError, 'does not match Required libraries'):
                        GATE.bind_plan(ip, pp)

    def test_table_and_plan_fields_share_normalization(self):
        cases = [
            (['API', 'ast (stdlib)', '`ast.parse`', 'sup/x.py'],
             'API | ast | `ast.parse` | receipt | sup/x.py'),
            (['API', 'ast (stdlib)', r'ast.parse\|ast.walk', 'sup/x.py'],
             r'API | ast | ast.parse\|ast.walk | receipt | sup/x.py'),
        ]
        for row, plan in cases:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as temp:
                ip = Path(temp) / 'issue.md'
                pp = Path(temp) / 'plan.json'
                ip.write_text(issue([row]))
                pp.write_text(json.dumps({'library_admission': [plan]}))
                with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                    GATE.bind_plan(ip, pp)
        row = ['API', 'ast (stdlib)', 'x' * 280, 'sup/x.py']
        plan = ' | '.join(['API', 'ast', 'x' * 280, 'receipt', 'sup/x.py'])
        with self.subTest(row='normalized row over 300 characters'), tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': [plan]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                with self.assertRaisesRegex(ValueError, '300 characters'):
                    GATE.bind_plan(ip, pp)
        raw = 'Need | json | ' + ('x    ' * 120) + ' | docs | a.py'
        with self.subTest(row='raw row over 300 but normalized within limit'):
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                normalized = GATE._admission().validate_admission([raw])[0]
            self.assertGreater(len(raw), 300)
            self.assertLessEqual(len(normalized), 300)
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([['x', 'ast (stdlib)', 'x', 'x.py']]))
            pp.write_text(json.dumps({'library_admission': [' | '.join(['x' * 80] * 5)]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                with self.assertRaisesRegex(ValueError, '300 characters'):
                    GATE.bind_plan(ip, pp)

    def test_escaped_pipe_survives_full_planner_validation_path(self):
        from sup.tests.test_tooling_library_admission import pilot

        table_row = ['API', 'ast (stdlib)', r'ast.parse\|ast.walk', 'sup/x.py']
        raw_row = r'API | ast | ast.parse\|ast.walk | receipt | sup/x.py'
        raw_plan = {
            'files': ['sup/x.py'],
            'approach': 'reuse existing parser',
            'reuse': 'ast',
            'tests': ['planner validation'],
            'library_admission': [raw_row],
        }
        with tempfile.TemporaryDirectory() as temp:
            issue_path = Path(temp) / 'issue.md'
            plan_path = Path(temp) / 'plan.json'
            issue_path.write_text(issue([table_row]), encoding='utf-8')
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                normalized = pilot.normalize(raw_plan, ['sup/x.py'])
                plan_path.write_text(json.dumps(normalized), encoding='utf-8')
                GATE.bind_plan(issue_path, plan_path)

    def test_escaped_pipe_round_trips_to_plan_prompt_and_pr_receipt(self):
        from sup.tests.test_tooling_library_admission import LibraryAdmission, pilot

        admission = LibraryAdmission()
        row = r'Plan | json | ast.parse\|ast.walk | docs | a.py'
        normalized = pilot.normalize(admission.plan([row]), admission.allowed)
        self.assertEqual(normalized['library_admission'], [row])
        self.assertNotIn('LIBGATE_ESCAPED_PIPE', json.dumps(normalized))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'plan.json'
            body = Path(temp) / 'body.md'
            admission.write_json(path, normalized)
            body.write_text('Summary\n', encoding='utf-8')
            prompt = admission.action('prompt', path)
            receipt = admission.action('body', body, path)
        for rendered in (prompt, receipt):
            self.assertIn(row, rendered)
            self.assertNotIn('LIBGATE_ESCAPED_PIPE', rendered)

    def test_stdlib_table_provider_maps_to_bare_plan_module(self):
        row = ['AST', 'ast (stdlib)', 'ast.parse', 'sup/x.py']
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': [
                'AST | ast | ast.parse | Python 3.12 docs | sup/x.py',
            ]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)

    def test_package_table_provider_must_match_bootstrap_version(self):
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'fake@9.9', 'x.api', 'x.py']]))

    def test_none_and_exception_rows_match_their_exact_forms(self):
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text('## Required libraries\n\nNone: the change only wires existing in-repo helpers\n\n'
                          'Existing helpers: repo:sup/engine/x.py#helper\n')
            pp.write_text(json.dumps({'library_admission': ['none | no generic logic is added']}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
                pp.write_text(json.dumps({'library_admission': [
                    'helper | repo:sup/engine/x.py#helper | helper | docs | x.py',
                ]}))
                with self.assertRaisesRegex(ValueError, 'does not match Required libraries'):
                    GATE.bind_plan(ip, pp)
            exception_issue = issue([[
                'exception: parse this format', 'exception',
                'candidate libraries lack recovery; spec: SPEC-2 section 1',
                'sup/x.py; edge-case tests: malformed input; bypass tests: bypass input',
            ]])
            ip.write_text(exception_issue)
            exception_row = (
                'exception | parse this format | candidate libraries lack recovery | '
                'SPEC-2 section 1 | edge-case tests:malformed input; '
                'bypass tests:bypass input')
            pp.write_text(json.dumps({'library_admission': [exception_row]}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)
                pp.write_text(json.dumps({'library_admission': [exception_row.replace(
                    'malformed input', 'wrong input')]}))
                with self.assertRaisesRegex(ValueError, 'does not match Required libraries'):
                    GATE.bind_plan(ip, pp)

    def test_first_party_provider_matches_exact_helper_row(self):
        row = ['Use helper', 'repo:sup/engine/tooling_admission.py#admitted_libraries',
               'admitted_libraries', 'sup/engine/library_gate.py']
        self.assertTrue(GATE.is_repo_provider(row[1]))
        self.assertFalse(GATE.is_repo_provider('repo:../bad.py#helper'))
        self.assertFalse(GATE.is_repo_provider('repo:sup/./x.py#helper'))
        with tempfile.TemporaryDirectory() as temp:
            ip, pp = Path(temp) / 'issue.md', Path(temp) / 'plan.json'
            ip.write_text(issue([row]))
            pp.write_text(json.dumps({'library_admission': [
                'Use helper | repo:sup/engine/tooling_admission.py#admitted_libraries | '
                'admitted_libraries | docs | sup/engine/library_gate.py']}))
            with mock.patch.dict(os.environ, {'PILOT_REQUIRE_REQUIRED_LIBRARIES': '1'}):
                GATE.bind_plan(ip, pp)

    def test_required_libraries_table_grammar_is_exact(self):
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'ast (stdlib)', 'x', 'x.py'],
                                          ['x', 'ast (stdlib)', 'x', 'x.py']]))
        with self.assertRaisesRegex(ValueError, 'malformed Required libraries'):
            GATE._required_section(issue([['x', 'ast (stdlib)', 'x']]))

    def test_imports_in_try_and_conditional_blocks_are_checked(self):
        for source in ('try:\n import unknown_x\nexcept ImportError:\n pass\n',
                       'if True:\n import unknown_x\n'):
            with self.subTest(source=source):
                base = self.commit({'module.py': ''})
                self.commit({'module.py': source})
                with self.assertRaisesRegex(ValueError, 'unapproved import'):
                    self.check_import(base, self.changed(['module.py']))

    def test_shell_only_changes_skip_python_minor_refusal(self):
        base = self.commit({'run.sh': 'true\n'})
        self.commit({'run.sh': 'echo ok\n'})
        with mock.patch.object(GATE.sys, 'version_info', (3, 13, 0)):
            self.check_import(base, self.changed(['run.sh']))


if __name__ == '__main__':
    unittest.main()
