"""First companion landing: reviewed override changes land, everything else refuses (#110)."""
from pathlib import Path
import shutil
import unittest

from sup.tests.test_ci0_companion import Companion, land

TARGET = 'sknana-tools/cmdlink.sh'
SOURCE = 'sup/cmdlink-worker.sh'


class OverrideTransition(unittest.TestCase):
    # Reuse the ci-0 fixture without re-running its tests.
    setUp = Companion.setUp
    git = Companion.git
    candidate = Companion.candidate

    def fixture(self, override=b'#!/bin/bash\necho reviewed change\n'):
        # The vendored import pinned the old override bytes; the candidate's
        # reviewed pilot source now differs (as #44 did for cmdlink-worker.sh).
        old = self.tools / TARGET
        old.write_text('#!/bin/bash\necho imported\n')
        old.chmod(0o755)
        record = self.candidate()
        active = self.root / 'deployment/generations' / ('c' * 64)
        active.mkdir(parents=True)
        shutil.copytree(self.tools, active / 'codex-tasks')
        removed = {str(Path('conductor') / 'evidence/old'): dict(sha256='b' * 64, executable=False)}
        record['transition']['removed'] = removed
        land.save(self.tree / 'companion/manifest.json', record)
        receipt = dict(manifest={'codex-tasks/' + n: r for n, r in {**record['files'], **removed}.items()})
        path = active.parent.parent / 'receipts' / (active.name + '.json')
        path.parent.mkdir()
        land.save(path, receipt)
        source = self.tree / SOURCE
        source.parent.mkdir(exist_ok=True)
        source.write_bytes(override)
        source.chmod(0o755)
        assembled = self.tree.parent / 'codex-tasks' / TARGET
        assembled.parent.mkdir(parents=True, exist_ok=True)
        assembled.write_bytes(land.companion_override_bytes(source))
        shutil.copystat(source, assembled)
        return record, active, source, assembled

    def test_reviewed_override_change_lands(self):
        record, active, _, _ = self.fixture()
        result = land.check_companion_transition(self.tree, active)
        self.assertEqual(result['mode'], 'reviewed-archive-removal')
        self.assertEqual(result['removed_members'], 1)

    def test_assembled_target_must_equal_candidate_source(self):
        for mutation in ('bytes', 'mode', 'missing', 'symlink'):
            with self.subTest(mutation=mutation):
                _, active, source, assembled = self.fixture()
                if mutation == 'bytes':
                    assembled.write_bytes(b'#!/bin/bash\necho hidden change\n')
                if mutation == 'mode':
                    assembled.chmod(0o644)
                if mutation == 'missing':
                    assembled.unlink()
                if mutation == 'symlink':
                    assembled.unlink()
                    assembled.symlink_to(source)
                with self.assertRaisesRegex(ValueError, 'override differs from candidate source: ' + TARGET):
                    land.check_companion_transition(self.tree, active)
                self.tearDown_fixture()

    def test_symlinked_or_missing_source_refuses(self):
        for mutation in ('symlink', 'missing'):
            with self.subTest(mutation=mutation):
                _, active, source, _ = self.fixture()
                if mutation == 'symlink':
                    real = self.root / 'elsewhere.sh'
                    real.write_bytes(source.read_bytes())
                    source.unlink()
                    source.symlink_to(real)
                else:
                    source.unlink()
                with self.assertRaisesRegex(ValueError, 'override differs from candidate source: ' + TARGET):
                    land.check_companion_transition(self.tree, active)
                self.tearDown_fixture()

    def test_vendored_member_change_still_refuses(self):
        _, active, _, _ = self.fixture()
        member = active / 'codex-tasks/devtools/source.py'
        member.write_text('changed vendored bytes\n')
        with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
            land.check_companion_transition(self.tree, active)

    def test_added_or_changed_transition_still_refuses(self):
        for key in ('added', 'changed'):
            with self.subTest(key=key):
                record, active, _, _ = self.fixture()
                record['transition'][key] = {'devtools/other': {}}
                land.save(self.tree / 'companion/manifest.json', record)
                with self.assertRaisesRegex(ValueError, 'differs beyond reviewed archive removal'):
                    land.check_companion_transition(self.tree, active)
                self.tearDown_fixture()

    def tearDown_fixture(self):
        # Reset per-subtest state built by fixture().
        for path in (self.tree / 'companion', self.tree.parent / 'codex-tasks',
                     self.root / 'deployment', self.tree / 'sup'):
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.exists():
                shutil.rmtree(path)
        (self.root / 'elsewhere.sh').unlink(missing_ok=True)
        (self.tools / TARGET).unlink(missing_ok=True)



if __name__ == '__main__':
    unittest.main()
