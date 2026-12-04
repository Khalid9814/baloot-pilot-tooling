"""Shared fixtures for spec preflight tests."""
import json
import hashlib
from pathlib import Path
import subprocess
import tempfile
import unittest

from sup.engine import spec_preflight


class SpecPreflightFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.git('init', '-q')
        self.git('config', 'user.email', 'pilot@example.invalid')
        self.git('config', 'user.name', 'Pilot Test')
        (self.root / 'sup/tests').mkdir(parents=True)
        (self.root / 'sup/tests/test_existing.py').write_text(
            'class Existing(unittest.TestCase):\n'
            '    def test_present(self):\n'
            '        self.assertTrue(True)\n', encoding='utf-8')
        self.git('add', '.')
        self.git('commit', '-qm', 'fixture')
        self.ref = self.git('rev-parse', 'HEAD').strip()
        self.initial_ref = self.ref
        self.spec_path = self.root / 'issue.md'
        self.write_spec(self.valid_spec())

    def tearDown(self):
        self.temporary.cleanup()

    def git(self, *args):
        result = subprocess.run(['git', *args], cwd=self.root,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                check=True, text=True)
        return result.stdout

    def valid_spec(self):
        return ('## Required libraries\n\n'
                'None: the change only wires existing in-repo helpers\n\n'
                'Existing helpers: repo:sup/engine/library_gate.py#derive_plan_rows\n\n'
                '## LIBRARY_ADMISSION\n\n'
                '```text\nnone | no generic logic is added\n```\n\n'
                '## Named test\n\n'
                '| Named test | Test file |\n|---|---|\n'
                '| existing: Existing.test_present | sup/tests/test_existing.py |\n\n'
                '## File budgets\n\n'
                '| file | current lines | added lines |\n|---|---|---|\n'
                '| `sup/tests/test_existing.py` | 3 | 0 |\n\n'
                '## Allowed files\n\n- `sup/tests/test_existing.py`\n')

    def run_check(self):
        return spec_preflight.check(self.spec_path, self.root, self.ref)

    def write_spec(self, value):
        self.spec_path.write_text(value, encoding='utf-8')

    def check_text(self, value):
        self.write_spec(value)
        return self.run_check()

    def assert_value_error(self, expected, function, *args):
        try:
            function(*args)
        except ValueError as error:
            self.assertEqual(expected, str(error))
        else:
            self.fail('expected ValueError')

    def commit(self, message):
        self.git('add', '.')
        self.git('commit', '-qm', message)
        return self.git('rev-parse', 'HEAD').strip()

    def add_seal(self, name, record='sup/checks/sample-extraction.json'):
        path = self.root / record
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"files": [' + json.dumps(name) + ']}',
                        encoding='utf-8')
        self.ref = self.commit('add seal')

    def add_entry_seal(self, entry, record, field='entry_sha256', include=None):
        entry_path = self.root / entry
        entry_path.parent.mkdir(parents=True, exist_ok=True)
        entry_path.write_text('x\n', encoding='utf-8')
        digest = hashlib.sha256(entry_path.read_bytes()).hexdigest()
        path = self.root / record
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {field: digest}
        if include:
            row['include'] = include
        path.write_text(json.dumps(row), encoding='utf-8')
        self.ref = self.commit('add entry seal')

    def assert_sealed_declaration(self, name, text):
        self.assertEqual(['sealed file not declared: ' + name], self.check_text(text))
        declared = text.replace('## Allowed files',
                                '## Sealed files\n\n- `' + name + '`\n\n## Allowed files')
        self.assertEqual([], self.check_text(declared))

    def add_vendor_seal(self, entry):
        member = entry.removeprefix('companion/')
        path = self.root / 'companion/manifest.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({'files': {member: {'sha256': 'a' * 64}}}),
                        encoding='utf-8')
        entry_path = self.root / entry
        entry_path.parent.mkdir(parents=True, exist_ok=True)
        entry_path.write_text('x\n', encoding='utf-8')
        self.ref = self.commit('add vendor seal')

    def spec_for_paths(self, paths):
        rows = '\n'.join(f'| `{name}` | 1 | 0 |' for name in paths)
        bullets = '\n'.join(f'- `{name}`' for name in paths)
        text = self.valid_spec().replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |', rows)
        return text.replace('- `sup/tests/test_existing.py`', bullets)

    def reset_fixture(self):
        self.git('reset', '--hard', self.initial_ref)
        self.git('clean', '-fd')
        self.ref = self.initial_ref
        self.write_spec(self.valid_spec())

    def with_budget(self, text, name, current, added):
        text = text.replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            f'| `{name}` | {current} | {added} |')
        return text.replace('- `sup/tests/test_existing.py`', f'- `{name}`')

    def budget_spec(self, rows):
        text = self.valid_spec().replace(
            '| `sup/tests/test_existing.py` | 3 | 0 |',
            '\n'.join(f'| `{name}` | {current} | {added} |'
                      for name, current, added in rows))
        allowed = '\n'.join(f'- `{name}`' for name, _, _ in rows)
        return text.replace('- `sup/tests/test_existing.py`', allowed)

