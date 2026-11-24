"""P0-51 generated reader lock regression coverage."""
import sys
import tempfile
from pathlib import Path
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))

import code_generation


class GeneratedLessonLock(unittest.TestCase):
    def test_materialize_creates_runtime_lock_target(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            generation = code_generation.materialize(
                root, {'baloot-autopilot3/prep.sh': b'echo ready\n'}, 'a' * 40
            )
            target = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'
            alias = generation / 'baloot-autopilot3/rules/standing-lessons.md.lock'
            self.assertTrue(target.is_file())
            self.assertTrue(alias.is_symlink())
            self.assertEqual(alias.resolve(), target)

    def test_materialize_preserves_regular_runtime_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / 'baloot-autopilot3/rules/standing-lessons.md.lock'
            target.parent.mkdir(parents=True)
            target.write_bytes(b'lock state')
            inode = target.stat().st_ino
            code_generation.materialize(
                root, {'baloot-autopilot3/prep.sh': b'echo ready\n'}, 'b' * 40
            )
            self.assertEqual(target.stat().st_ino, inode)
            self.assertEqual(target.read_bytes(), b'lock state')

    def test_materialize_refuses_symlink_runtime_lock(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            rules = root / 'baloot-autopilot3/rules'
            rules.mkdir(parents=True)
            target = rules / 'standing-lessons.md.lock'
            target.symlink_to(root / 'elsewhere')
            with self.assertRaisesRegex(ValueError, 'unsafe lesson runtime lock'):
                code_generation.materialize(
                    root, {'baloot-autopilot3/prep.sh': b'echo ready\n'}, 'c' * 40
                )


if __name__ == '__main__':
    unittest.main()
