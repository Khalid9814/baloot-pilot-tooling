"""F217: replacement must serialize cooperating edits and reject outside edits."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'safe-edit.py'
HARNESS = '''
import pathlib, runpy, subprocess, sys, time
script, target, old, new, ready, release, outside = sys.argv[1:]
real_run = subprocess.run
def validate(*args, **kwargs):
    result = real_run(*args, **kwargs)
    pathlib.Path(ready).touch()
    if outside:
        pathlib.Path(target).write_text('a=1\\nb=2\\n')
    deadline = time.monotonic() + 8
    while release and not pathlib.Path(release).exists():
        if time.monotonic() > deadline: raise RuntimeError('test validation barrier expired')
        time.sleep(.01)
    return result
subprocess.run = validate
sys.argv = [script, target, old, new]
runpy.run_path(script, run_name='__main__')
'''


class SafeEdit(unittest.TestCase):
    def fixture(self, root):
        target = root / 'pilot.sh'
        target.write_text('a=1\nb=1\n')
        target.chmod(0o751)
        for name, text in [('old-a', 'a=1'), ('new-a', 'a=2'), ('old-b', 'b=1'), ('new-b', 'b=2')]:
            (root / name).write_text(text)
        return target

    def test_uncooperative_edit_during_validation_is_retained_and_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = self.fixture(root)
            result = subprocess.run([sys.executable, '-c', HARNESS, str(SCRIPT), str(target),
                                     str(root/'old-a'), str(root/'new-a'), str(root/'ready'), '', 'outside'],
                                    capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertIn('changed', result.stderr)
            self.assertEqual(target.read_text(), 'a=1\nb=2\n')

    def test_cooperating_disjoint_edits_both_survive_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = self.fixture(root)
            ready, release = root/'first-ready', root/'release'
            first = subprocess.Popen([sys.executable, '-c', HARNESS, str(SCRIPT), str(target),
                                      str(root/'old-a'), str(root/'new-a'), str(ready), str(release), ''],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            second = None
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(ready.exists())
                second = subprocess.Popen([sys.executable, '-c', HARNESS, str(SCRIPT), str(target),
                                           str(root/'old-b'), str(root/'new-b'), str(root/'second-ready'), '', ''],
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                # The second validator cannot see the stale original while the
                # first transaction still owns the target's stable lock.
                time.sleep(.3)
                self.assertFalse((root/'second-ready').exists())
            finally:
                release.touch()
                output1 = first.communicate(timeout=10)
                if second is not None:
                    output2 = second.communicate(timeout=10)
            self.assertEqual(first.returncode, 0, output1)
            self.assertEqual(second.returncode, 0, output2)
            self.assertEqual(target.read_text(), 'a=2\nb=2\n')
            self.assertEqual(target.stat().st_mode & 0o777, 0o751)


if __name__ == '__main__':
    unittest.main()
