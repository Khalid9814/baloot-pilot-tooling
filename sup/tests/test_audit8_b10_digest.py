"""F248: review input must include operative corrections after historical prefixes."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('b10_digest', SUP/'lessons-digest.py')
lessons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lessons)


class OperativeLessons(unittest.TestCase):
    def test_cli_keeps_complete_correction_after_long_historical_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source, target = root/'lessons.md', root/'digest.md'
            correction = 'Bot P2 threads stay OPEN; acceptance requires both independent agents on the exact head.'
            source.write_text('STANDING LESSONS\n220. '+('Historical assignment narrative. '*15)+'\n'+correction+'\n')
            result = subprocess.run([sys.executable, str(SUP/'lessons-digest.py'), str(source), str(target)],
                                    capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(correction, target.read_text())

    def test_live_lesson_220_rule_is_delivered_to_already_corrected_dispatcher(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = SUP.parent/'rules/standing-lessons.md'
            target = Path(tmp)/'digest.md'
            lessons.main(str(source), str(target))
            text = target.read_text()
            lesson = next(line for line in text.splitlines() if line.startswith('220. '))
            self.assertIn('P2', lesson)
            self.assertIn('thread', lesson.lower())
            # The other half of the original finding was fixed in fc66374.
            dispatcher = (SUP.parent/'baloot-autoreview-cloud.sh').read_text()
            self.assertIn('after deferring leave the thread OPEN and visible', dispatcher)
            self.assertNotIn('after deferring you MUST reply to and RESOLVE', dispatcher)


if __name__ == '__main__':
    unittest.main()
