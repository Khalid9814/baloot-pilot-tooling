"""F247: number allocation and append are one serialized transaction."""
import os
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from sup import lesson_index as li

SCRIPT = Path(__file__).resolve().parents[1] / 'add-lesson.sh'
TEXT = 'Keep lesson allocation serialized through the completed append and sync publication.'


class LessonAppend(unittest.TestCase):
    def fixture(self, root):
        pilot, queue = root/'pilot', root/'queue'
        (pilot/'rules').mkdir(parents=True)
        queue.mkdir()
        lessons = pilot/'rules/standing-lessons.md'
        lessons.write_text('STANDING LESSONS\n1. An existing sufficiently long lesson for the test fixture.\n')
        (pilot/'sup').mkdir()
        (pilot/'sup/lesson_inventory.py').write_bytes((Path(__file__).resolve().parents[1]/'lesson_inventory.py').read_bytes())
        (pilot/'sup/lesson_index.py').write_bytes((Path(__file__).resolve().parents[1]/'lesson_index.py').read_bytes())
        shutil.copytree(Path(__file__).resolve().parents[1]/'lessons', pilot/'sup/lessons')
        for name, value in zip(li.FILES, (li.bootstrap(lessons.read_text()), li.empty_core(), li.empty_routing())):
            (lessons.parent/name).write_text(json.dumps(value))
        script = root/'add-lesson.sh'
        script.write_text(SCRIPT.read_text().replace('/home/khalid/work/baloot-autopilot3', str(pilot))
                          .replace('/home/khalid/work/codex-tasks/sknana-cmd', str(queue)))
        return script, lessons, queue

    def test_concurrent_allocation_does_not_duplicate_or_hide_lessons(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script, lessons, queue = self.fixture(root)
            bindir = root/'bin'
            bindir.mkdir()
            barrier = root/'release'
            # Interpose at the existing maximum-number read. Without the
            # transaction lock both appends read the same maximum.
            sort = bindir/'sort'
            sort.write_text('#!/bin/bash\n/usr/bin/sort "$@"\ntouch "'+str(root)+'/ready-$$"\n'
                            'for ((i=0;i<500;i++)); do [ -e "'+str(barrier)+'" ] && exit 0; /bin/sleep .01; done\nexit 1\n')
            sort.chmod(0o755)
            env = dict(os.environ, PATH=str(bindir)+':/usr/bin:/bin')
            procs = [subprocess.Popen(['bash', str(script), TEXT+str(i)], env=env,
                                      text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(2)]
            try:
                deadline = time.monotonic()+3
                while not list(root.glob('ready-*')) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertTrue(list(root.glob('ready-*')))
                time.sleep(.3)
                self.assertEqual(len(list(root.glob('ready-*'))), 1)
            finally:
                barrier.touch()
                results = [p.communicate(timeout=10) for p in procs]
            self.assertEqual([p.returncode for p in procs], [0, 0], results)
            self.assertEqual(re.findall(r'(?m)^(\d+)\. ', lessons.read_text()), ['1', '2', '3'])
            commands = list(queue.glob('*.cmd'))
            self.assertEqual(len(commands), 2)
            self.assertTrue(all(p.read_text() == 'ap3-sync\n' for p in commands))

    def test_duplicate_inventory_is_reported_without_append_or_sync(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, lessons, queue = self.fixture(Path(tmp))
            before = lessons.read_text()+'1. A duplicate lesson must be repaired before a fresh append.\n'
            lessons.write_text(before)
            result = subprocess.run(['bash', str(script), TEXT], capture_output=True, text=True, timeout=10)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(lessons.read_text(), before)
            self.assertFalse(list(queue.glob('*.cmd')))


if __name__ == '__main__':
    unittest.main()
