import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup.tests.test_ci_test_scope import ScopeFixture, REPO


class ScopeDataReaderTests(ScopeFixture):
    def test_generic_ancestors_do_not_match_readers_or_manifests(self):
        self.write(
            'sup/tests/test_generic.py',
            "A = 'sup'\nB = 'sup/tests'\n",
        )
        self.write('sup/unrelated/test-data.json', '{"value": 1}\n')
        self.write('sup/change.py', 'VALUE=2\n')
        self.commit('add unrelated data')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/change.py', 'VALUE=3\n')
        self.commit('change source')
        modules = self.modules()['modules']
        self.assertNotIn('test_generic.py', modules)

    def test_manifest_only_maps_own_directory_or_referenced_path(self):
        self.write('sup/elsewhere/nested.json', '{"value": "unrelated"}\n')
        self.write('sup/checks/test-data.json', '{"value": "reader.py"}\n')
        self.write('sup/checks/reader.py', 'VALUE=2\n')
        self.write('sup/tests/test_manifest_parent.py', "VALUE='sup'\n")
        self.commit('manifest fixtures')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/checks/reader.py', 'VALUE=3\n')
        self.commit('reader change')
        self.assertNotIn('test_manifest_parent.py', self.modules()['modules'])

    def test_import_depth_one_two_and_transitive(self):
        self.write('sup/gamma.py', 'import sup.alpha\n')
        self.write('sup/tests/test_chain.py', 'import sup.gamma\n')
        self.commit('chain fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.commit('change alpha')
        config = self.root/'sup/ci/test-scope.json'
        value = json.loads(config.read_text())
        value['import_depth'] = 1
        config.write_text(json.dumps(value))
        one = set(self.modules()['modules'])
        self.assertTrue({'test_direct.py', 'test_transitive.py'} <= one)
        self.assertNotIn('test_chain.py', one)
        value['import_depth'] = 2
        config.write_text(json.dumps(value))
        self.assertIn('test_chain.py', self.modules()['modules'])
        value['import_depth'] = 'transitive'
        config.write_text(json.dumps(value))
        self.assertIn('test_chain.py', self.modules()['modules'])

    def test_string_referenced_runner_is_reverse_reachable(self):
        self.write('sup/primary_evidence.py', 'from sup.primary_evidence_parts import identity\n')
        self.write('sup/primary_evidence_parts/__init__.py', 'identity = True\n')
        self.write('sup/tests/test_primary_evidence_identity_bounds.py', "RUNNER='sup/primary_evidence.py'\n")
        self.commit('path runner fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/primary_evidence_parts/__init__.py', 'identity = False\n')
        self.commit('change extracted part')
        self.assertIn('test_primary_evidence_identity_bounds.py', self.modules()['modules'])

    def test_high_risk_reader_expansion_and_cmdlink_pathreader_fixture(self):
        self.write('sup/cmdlink/source.py', 'VALUE=2\n')
        self.commit('cmdlink source change')
        modules = set(self.modules()['modules'])
        self.assertIn('test_pathreader.py', modules)
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/prep/source.py', 'VALUE=2\n')
        self.commit('prep change')
        self.assertIn('test_pathreader.py', self.modules()['modules'])
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/checks/source.py', 'VALUE=2\n')
        self.commit('reader change')
        self.assertIn('test_pathreader.py', self.modules()['modules'])

    def test_MUTATION_PREP_READER_PREFIX_DROPPED(self):
        self.write('sup/prep/prep_only.py', 'VALUE=1\n')
        self.write('sup/checks/prep_only_reader.py',
                   "SOURCE='reader-prefix:sup/prep/'\n")
        self.write('sup/tests/test_prep_only_reader.py',
                   'from sup.checks import prep_only_reader\n')
        self.commit('prep reader fixture')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/prep/prep_only.py', 'VALUE=2\n')
        self.commit('change prep-only reader target')
        self.assertIn('test_prep_only_reader.py', self.modules()['modules'])

    def test_deleted_json_manifest_is_read_from_trusted_base(self):
        self.write('sup/data/old.json', '{"files": ["sup/alpha.py"]}\n')
        self.commit('manifest base')
        self.base = self.git('rev-parse', 'HEAD')
        self.write('sup/alpha.py', 'VALUE=2\n')
        self.git('rm', 'sup/data/old.json')
        self.commit('change data and delete manifest')
        self.assertIn('test_direct.py', self.modules()['modules'])


class IsolationSelectionHandoffTests(unittest.TestCase):
    def test_enforcement_entry_preserves_selection_through_isolation_filter(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)/'repo'
            (root/'sup/ci').mkdir(parents=True)
            (root/'sup/tests').mkdir(parents=True)
            (root/'sup/test-isolated.sh').write_text((REPO/'sup/test-isolated.sh').read_text())
            (root/'sup/enforcement-selftest.sh').write_text((REPO/'sup/enforcement-selftest.sh').read_text())
            (root/'sup/ci/run_unittests.py').write_text((REPO/'sup/ci/run_unittests.py').read_text())
            selected_source = '\n'.join((
                'import unittest',
                '',
                'class Selected(unittest.TestCase):',
                '    def test_selected(self):',
                '        pass',
                '',
            ))
            (root / 'sup/tests/test_selected.py').write_text(selected_source)
            selection = root/'.pilot-test-selection.json'
            selection.write_text(json.dumps({'modules': ['test_selected.py']}))
            selection.chmod(0o600)
            tools, cli = Path(temp)/'tools', Path(temp)/'cli'
            tools.mkdir()
            (cli / 'bin').mkdir(parents=True)
            (cli/'package.json').write_text('{"name":"@openai/codex","version":"1"}')
            (cli/'bin/codex.js').write_text('')
            host = Path(temp) / 'host'
            (host / '.config').mkdir(parents=True)
            fakebin = Path(temp) / 'bin'
            fakebin.mkdir()
            fake = fakebin/'bwrap'
            fake.write_text('''#!/usr/bin/env python3
import os
import subprocess
import sys

a = sys.argv[1:]
if a[-1:] == ['/bin/true'] or a[-2:] == ['--','/bin/true']:
    raise SystemExit(0)
env = os.environ.copy()
i = 0
while i < len(a) and a[i] != '--':
    if a[i] == '--unsetenv':
        env.pop(a[i + 1], None)
        i += 2
    elif a[i] == '--setenv':
        env[a[i + 1]] = a[i + 2]
        i += 3
    elif a[i] in ('--ro-bind', '--bind'):
        i += 3
    elif a[i] in ('--tmpfs', '--chdir', '--dev', '--proc'):
        i += 2
    else:
        i += 1
cmd = a[i + 1:]
if len(cmd) >= 3 and cmd[0] == 'bash' and cmd[1] == '-c':
    cmd = cmd[4:]
raise SystemExit(subprocess.run(cmd, env=env).returncode)
''')
            fake.chmod(0o755)
            env = os.environ.copy()
            env.update({'PATH': f'{fakebin}:{env.get("PATH", "")}', 'HOME': str(host),
                        'PILOT_TREE': str(root), 'PILOT_TEST_TOOLS_ROOT': str(tools),
                        'PILOT_CODEX_INSTALL': str(cli), 'PILOT_TEST_HOST_HOME': str(host),
                        'PILOT_TEST_HOST_CONFIG': str(host/'.config'),
                        'PILOT_TEST_SELECTION_FILE': str(selection)})
            env.pop('PILOT_TEST_ROOT', None)
            result = subprocess.run(['bash', str(root/'sup/enforcement-selftest.sh')],
                                    env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('test_selected', result.stderr)
            self.assertIn('Ran 1 test', result.stderr)


if __name__ == '__main__':
    unittest.main()
