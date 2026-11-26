"""Static resolver boundary regressions for the named-test gate."""
import subprocess
import tempfile
import unittest
from pathlib import Path

from sup.tests.test_tooling_named_tests import gate


class NamedTestResolverRegressions(unittest.TestCase):
    def candidate(self, base_files, candidate_files, issue):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            def git(*args):
                return subprocess.run(
                    ['git', *args], cwd=root, check=True, capture_output=True,
                    text=True, timeout=10).stdout.strip()

            git('init', '-q')
            git('config', 'user.name', 'test')
            git('config', 'user.email', 'test@example.invalid')
            for path, source in base_files.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding='utf-8')
            if not base_files:
                (root / 'README').write_text('fixture\n', encoding='utf-8')
            git('add', '.')
            git('commit', '-qm', 'base')
            base = git('rev-parse', 'HEAD')
            for path, source in candidate_files.items():
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(source, encoding='utf-8')
            git('add', '-A')
            git('commit', '--allow-empty', '-qm', 'candidate')
            candidate = git('rev-parse', 'HEAD')
            issue_path = root / 'issue.md'
            issue_path.write_text(issue, encoding='utf-8')
            return gate.check(root, base, candidate, issue_path)

    def test_relative_import_from_package_init_resolves(self):
        report = self.candidate(
            {}, {
                'sup/tests/test_sample.py': (
                    'import unittest\n'
                    'from sup.tests.support import WrappedMethods\n'
                    'class SampleTests(WrappedMethods, unittest.TestCase):\n'
                    '    pass\n'),
                'sup/tests/support/__init__.py': (
                    'from .mixins.leaf import LeafMethods\n'
                    'class WrappedMethods(LeafMethods):\n'
                    '    pass\n'),
                'sup/tests/support/mixins/leaf.py': (
                    'class LeafMethods:\n'
                    '    def test_from_package_init(self):\n'
                    '        pass\n'),
            },
            '| Named test |\n|---|\n| SampleTests.test_from_package_init |\n')
        self.assertEqual(report['state'], 'pass')

    def test_changed_mixin_method_counts_for_unchanged_testcase(self):
        base = {
            'sup/tests/test_sample.py': (
                'import unittest\n'
                'from sup.tests.support.mixins.methods import Methods\n'
                'class SampleTests(Methods, unittest.TestCase):\n'
                '    pass\n'),
            'sup/tests/support/mixins/methods.py': 'class Methods:\n    pass\n',
        }
        candidate = {
            'sup/tests/test_sample.py': base['sup/tests/test_sample.py'],
            'sup/tests/support/mixins/methods.py': (
                'class Methods:\n'
                '    def test_added(self):\n'
                '        pass\n'),
        }
        report = self.candidate(
            base, candidate,
            '| Named test |\n|---|\n| SampleTests.test_added |\n')
        self.assertEqual(report['state'], 'pass')

    def test_unchanged_inherited_test_does_not_satisfy_new_requirement(self):
        unchanged = {
            'sup/tests/test_sample.py': (
                'import unittest\n'
                'from sup.tests.support.mixins.methods import Methods\n'
                'class SampleTests(Methods, unittest.TestCase):\n'
                '    pass\n'),
            'sup/tests/support/mixins/methods.py': (
                'class Methods:\n'
                '    def test_old(self):\n'
                '        pass\n'),
        }
        report = self.candidate(
            unchanged, unchanged,
            '| Named test |\n|---|\n| SampleTests.test_old |\n')
        self.assertEqual(report['state'], 'refuse')

    def test_helper_testcase_file_does_not_satisfy_requirement(self):
        report = self.candidate(
            {}, {'sup/tests/helper.py': (
                'import unittest\n'
                'class HelperTests(unittest.TestCase):\n'
                '    def test_value(self):\n'
                '        pass\n')},
            '| Named test |\n|---|\n| HelperTests.test_value |\n')
        self.assertEqual(report['state'], 'refuse')


if __name__ == '__main__':
    unittest.main()
