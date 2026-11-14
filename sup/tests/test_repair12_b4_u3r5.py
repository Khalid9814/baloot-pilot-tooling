"""First companion import separates vendored inputs from candidate overrides."""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import landing as land


class CompanionTransition(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.tree = self.root / 'candidate'
        self.tree.mkdir()
        land.git(self.tree, 'init', '-q')
        (self.tree / 'rules').mkdir()
        (self.tree / 'rules/standing-lessons.md').write_text('fixture\n')
        shutil.copytree(ROOT / 'companion', self.tree / 'companion')
        for source in land.COMPANION_OVERRIDES:
            path = self.tree / source
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / source, path)
        land.git(self.tree, 'add', '.')
        land.git(self.tree, '-c', 'user.name=fixture', '-c', 'user.email=fixture@invalid',
                 '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture')
        self.manifest = land.checked_companion(self.tree)
        self.active = self.root / 'deployment/generations' / ('c' * 64)
        shutil.copytree(self.tree / 'companion', self.active / 'codex-tasks')
        (self.active / 'codex-tasks/manifest.json').unlink()
        self.receipt = self.active.parent.parent / 'receipts' / (self.active.name + '.json')
        self.receipt.parent.mkdir()
        self.baseline = {**self.manifest['files'], **self.manifest['transition']['removed']}
        self.save_receipt()
        self.assembly = self.root / 'assembly'
        land.assemble_candidate(self.tree, self.assembly)
        self.pilot = self.assembly / 'baloot-autopilot3'

    def save_receipt(self):
        land.save(self.receipt, dict(manifest={'codex-tasks/' + n: r for n, r in self.baseline.items()}))

    def check(self):
        return land.check_companion_transition(self.pilot, self.active)

    def test_changed_override_sources_pass_with_exact_candidate_targets(self):
        for source, target in land.COMPANION_OVERRIDES.items():
            path = self.tree / source
            path.write_bytes(path.read_bytes() + b'\n# reviewed candidate change\n')
            path.chmod(0o750)
        shutil.rmtree(self.assembly)
        land.assemble_candidate(self.tree, self.assembly)
        result = self.check()
        self.assertEqual(result['mode'], 'reviewed-archive-removal')
        self.assertEqual(result['removed_members'], 68)
        for source, target in land.COMPANION_OVERRIDES.items():
            candidate = self.pilot / source
            installed = self.assembly / 'codex-tasks' / target
            self.assertEqual(installed.read_bytes(), candidate.read_bytes())
            self.assertEqual(installed.stat().st_mode & 0o777, candidate.stat().st_mode & 0o777)
            self.assertNotEqual(installed.read_bytes(), (self.active / 'codex-tasks' / target).read_bytes())

    def test_tampered_override_target_bytes_modes_missing_and_symlink_refuse(self):
        for source, target in land.COMPANION_OVERRIDES.items():
            path = self.assembly / 'codex-tasks' / target
            original, mode = path.read_bytes(), path.stat().st_mode & 0o777
            for mutation in ('bytes', 'executable', 'permissions', 'missing', 'symlink'):
                with self.subTest(target=target, mutation=mutation):
                    if mutation == 'bytes': path.write_bytes(original + b'tamper')
                    if mutation == 'executable': path.chmod(mode ^ 0o111)
                    if mutation == 'permissions': path.chmod(mode ^ 0o020)
                    if mutation == 'missing': path.unlink()
                    if mutation == 'symlink':
                        path.unlink()
                        path.symlink_to(self.pilot / source)
                    with self.assertRaisesRegex(ValueError, 'override differs from candidate source'):
                        self.check()
                    if path.is_symlink(): path.unlink()
                    path.write_bytes(original)
                    path.chmod(mode)

    def test_changed_live_override_bytes_and_modes_are_allowed(self):
        for target in land.COMPANION_OVERRIDES.values():
            path = self.active / 'codex-tasks' / target
            path.write_bytes(b'different prior reviewed override\n')
            path.chmod(0o600)
            self.baseline[target] = dict(sha256=land.digest(path.read_bytes()), executable=False)
        self.save_receipt()
        self.check()

    def test_vendored_byte_mode_added_and_missing_refuse_even_with_resealed_receipt(self):
        path = self.active / 'codex-tasks/devtools/common.py'
        original, mode = path.read_bytes(), path.stat().st_mode & 0o777
        baseline = copy.deepcopy(self.baseline)
        for mutation in ('bytes', 'mode', 'added', 'missing'):
            for reseal in (False, True):
                with self.subTest(mutation=mutation, reseal=reseal):
                    if mutation == 'bytes': path.write_bytes(original + b'tamper')
                    if mutation == 'mode': path.chmod(mode ^ 0o111)
                    if mutation == 'added': (path.parent / 'added.py').touch()
                    if mutation == 'missing': path.unlink()
                    if reseal:
                        self.baseline = {**land.companion_inventory(self.active / 'codex-tasks'),
                                         **self.manifest['transition']['removed']}
                        self.save_receipt()
                    with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
                        self.check()
                    path.write_bytes(original)
                    path.chmod(mode)
                    (path.parent / 'added.py').unlink(missing_ok=True)
                    self.baseline = copy.deepcopy(baseline)
                    self.save_receipt()

    def test_live_override_membership_remains_exact(self):
        target = next(iter(land.COMPANION_OVERRIDES.values()))
        path = self.active / 'codex-tasks' / target
        path.unlink()
        del self.baseline[target]
        self.save_receipt()
        with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
            self.check()

    def test_override_cannot_introduce_a_target_absent_from_vendored_manifest(self):
        target = next(iter(land.COMPANION_OVERRIDES.values()))
        manifest = copy.deepcopy(self.manifest)
        del manifest['files'][target]
        (self.pilot / 'companion' / target).unlink()
        land.save(self.pilot / 'companion/manifest.json', manifest)
        (self.active / 'codex-tasks' / target).unlink()
        del self.baseline[target]
        self.save_receipt()
        with self.assertRaisesRegex(ValueError, 'override differs from candidate source'):
            self.check()

    def test_changed_vendored_candidate_and_manifest_refuse(self):
        path = self.pilot / 'companion/devtools/common.py'
        path.write_bytes(path.read_bytes() + b'tamper')
        manifest = copy.deepcopy(self.manifest)
        manifest['files']['devtools/common.py']['sha256'] = land.digest(path.read_bytes())
        land.save(self.pilot / 'companion/manifest.json', manifest)
        with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
            self.check()

    def test_all_reviewed_archive_removals_stay_exact(self):
        original = copy.deepcopy(self.baseline)
        archived = next(iter(self.manifest['transition']['removed']))
        extra = str(Path('conductor') / 'evidence' / 'unexpected')
        for mutation in ('hash', 'missing', 'added', 'mode'):
            with self.subTest(mutation=mutation):
                if mutation == 'hash': self.baseline[archived]['sha256'] = 'f' * 64
                if mutation == 'missing': del self.baseline[archived]
                if mutation == 'added': self.baseline[extra] = self.baseline[archived]
                if mutation == 'mode': self.baseline[archived]['executable'] = not self.baseline[archived]['executable']
                self.save_receipt()
                with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
                    self.check()
                self.baseline = copy.deepcopy(original)
                self.save_receipt()


if __name__ == '__main__':
    unittest.main()
