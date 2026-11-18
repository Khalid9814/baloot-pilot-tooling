"""The one approved landing transition cannot be selected by candidate state."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sup.checks.size_guard import (
    DEBT, LANDING_TRANSITION_BASE, check,
)
from sup.checks.size_inventory import vendor_seal

ORIGIN = 'c58ef4f0e47e44b8aa11c710df8706de70923bfb'


class SizeMigrationLanding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[2]

    def test_exact_transition_passes_and_only_its_exact_anchor_rows_are_admitted(self):
        errors, report = check(self.root, LANDING_TRANSITION_BASE, migration=True,
                               git_root=self.root)
        self.assertEqual(errors, [])
        self.assertEqual(len(report), 10)
        for field, replacement in (('base_blob', 'f' * 40), ('count', 1),
                                   ('bytes', 1), ('sha256', 'f' * 64)):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temp:
                candidate = Path(temp) / 'candidate'
                shutil.copytree(self.root, candidate, ignore=shutil.ignore_patterns('.git'))
                policy_path = candidate / 'sup/checks/other-text-debt.json'
                data = json.loads(policy_path.read_text())
                data['exceptions'][0][field] = replacement
                policy_path.write_text(json.dumps(data) + '\n')
                with self.assertRaisesRegex(ValueError, 'text debt not frozen'):
                    check(candidate, LANDING_TRANSITION_BASE, migration=True,
                          git_root=self.root)

    def test_only_exact_transition_base_may_migrate(self):
        for base in ('45b782d09210287ecf4bf3f89557f3ad2ece682e',
                     '66390d18fde2a3c240650fb88bcce24c6c31b0b0', 'f' * 40):
            with self.subTest(base=base), self.assertRaisesRegex(ValueError, 'restricted'):
                check(self.root, base, migration=True, git_root=self.root)

    def test_transition_refuses_a_base_that_already_has_size_debt_policy(self):
        with patch('sup.checks.size_guard.base_inventory',
                   side_effect=[{}, {DEBT: {'blob': 'a' * 40}}]):
            with self.assertRaisesRegex(ValueError, 'already has a size debt policy'):
                check(self.root, LANDING_TRANSITION_BASE, migration=True, git_root=self.root)

    def test_vendor_origin_requires_exact_base_and_identical_manifest_and_members(self):
        def git(root, *args):
            return subprocess.check_output(['git', '-C', str(root), *args])

        def read(root, name):
            path = root / name
            return path.read_bytes() if path.is_file() else None

        seal = vendor_seal(self.root, self.root, LANDING_TRANSITION_BASE, git, read,
                           manifest_origin=ORIGIN)
        self.assertTrue(seal)
        with self.assertRaisesRegex(ValueError, 'restricted'):
            vendor_seal(self.root, self.root, '45b782d09210287ecf4bf3f89557f3ad2ece682e',
                        git, read, manifest_origin=ORIGIN)
        with tempfile.TemporaryDirectory() as temp:
            candidate = Path(temp) / 'candidate'
            shutil.copytree(self.root / 'companion', candidate / 'companion')
            manifest = json.loads((candidate / 'companion/manifest.json').read_text())
            member = next(iter(manifest['files']))
            path = candidate / 'companion' / member
            original = path.read_bytes()
            path.write_bytes(original + b'changed')
            with self.assertRaisesRegex(ValueError, 'sealed vendor member differs'):
                vendor_seal(candidate, self.root, LANDING_TRANSITION_BASE, git,
                            lambda root, name: (root / name).read_bytes(), manifest_origin=ORIGIN)
            path.write_bytes(original)
            manifest_path = candidate / 'companion/manifest.json'
            manifest_path.write_bytes(manifest_path.read_bytes() + b' ')
            with self.assertRaisesRegex(ValueError, 'differs from trusted base'):
                vendor_seal(candidate, self.root, LANDING_TRANSITION_BASE, git,
                            lambda root, name: (root / name).read_bytes(), manifest_origin=ORIGIN)

    def test_trusted_qualification_overwrites_inherited_migration_flag(self):
        from sup.tests import test_landing as fixture

        land = fixture.land
        target = LANDING_TRANSITION_BASE
        other = '45b782d09210287ecf4bf3f89557f3ad2ece682e'
        for inherited in (None, '', '0', '1'):
            for base, expected in ((other, '0'), (target, '1')):
                harness = fixture.Landing()
                harness.setUp()
                try:
                    evidence_dir = harness.root / 'evidence'
                    report_path = evidence_dir / 'private/e2e-report.json'
                    observed = []

                    def execute(command, **kwargs):
                        observed.append(kwargs['env']['PILOT_SIZE_BOOTSTRAP_MIGRATION'])
                        if 'e2e/run.sh' in str(command):
                            report_path.parent.mkdir(parents=True, exist_ok=True)
                            report_path.write_text(json.dumps(fixture.report(harness.stage)))
                        return subprocess.CompletedProcess(command, 0)

                    env_patch = patch.dict(os.environ, {}, clear=False)
                    with env_patch:
                        if inherited is None:
                            os.environ.pop('PILOT_SIZE_BOOTSTRAP_MIGRATION', None)
                        else:
                            os.environ['PILOT_SIZE_BOOTSTRAP_MIGRATION'] = inherited
                        with patch.object(land, 'check_companions'), \
                             patch.object(land.subprocess, 'run', side_effect=execute):
                            land.qualify(harness.stage, evidence_dir, {},
                                         source_root=harness.tree, trusted_base=base)
                    self.assertEqual(observed, [expected, expected])
                finally:
                    harness.cleanup()


if __name__ == '__main__':
    unittest.main()
