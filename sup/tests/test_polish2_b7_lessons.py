"""Lesson outbox recovery and continuation encoding, using disposable roots."""
import hashlib
import json
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from sup import lesson_index as li

ROOT=Path(__file__).resolve().parents[2]


class Lessons(unittest.TestCase):
    def fixture(self,root):
        (root/'rules').mkdir();(root/'queue').mkdir();(root/'sup').mkdir()
        (root/'rules/standing-lessons.md').write_text('1. An earlier lesson with sufficient detail to be valid.\n')
        (root/'sup/lesson_inventory.py').write_bytes((Path(__file__).resolve().parents[1]/'lesson_inventory.py').read_bytes())
        (root/'sup/lesson_index.py').write_bytes((Path(__file__).resolve().parents[1]/'lesson_index.py').read_bytes())
        shutil.copytree(Path(__file__).resolve().parents[1]/'lessons', root/'sup/lessons')
        for name, value in zip(li.FILES, (li.bootstrap((root/'rules/standing-lessons.md').read_text()), li.empty_core(), li.empty_routing())):
            (root/'rules'/name).write_text(json.dumps(value))
        script=root/'add-lesson.sh';script.write_text((ROOT/'sup/add-lesson.sh').read_text().replace(
            '/home/khalid/work/baloot-autopilot3',str(root)).replace('/home/khalid/work/codex-tasks/sknana-cmd',str(root/'queue')))
        return script

    def test_G174_failed_sync_publication_resumes_without_duplicate_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);script=self.fixture(root)
            text='Keep durable retry intent when a lesson is installed before synchronization.'
            identity=hashlib.sha256(text.encode()).hexdigest()
            blocked=root/'queue'/('lesson-'+identity+'-2.cmd');blocked.mkdir()
            (root/'bin').mkdir();mv=root/'bin/mv'
            mv.write_text('#!/bin/bash\ncase "${@: -1}" in *.cmd) [ -f "'+str(root/'allow-sync')+'" ] || exit 7;; esac\nexec /usr/bin/mv "$@"\n');mv.chmod(0o755)
            env=dict(os.environ,PATH=str(root/'bin')+':'+os.environ['PATH'])
            first=subprocess.run(['bash',str(script),text],env=env,capture_output=True,text=True)
            self.assertNotEqual(first.returncode,0,first.stdout+first.stderr)
            self.assertIn(text,(root/'rules/standing-lessons.md').read_text())
            self.assertTrue((root/'rules/.standing-lessons.pending').is_file())
            blocked.rmdir()
            (root/'allow-sync').touch()
            second=subprocess.run(['bash',str(script),text],env=env,capture_output=True,text=True)
            self.assertEqual(second.returncode,0,second.stdout+second.stderr)
            self.assertEqual((root/'rules/standing-lessons.md').read_text().count(text),1)
            self.assertEqual(blocked.read_text(),'ap3-sync\n')
            self.assertFalse((root/'rules/.standing-lessons.pending').exists())

    def test_G177_numbered_body_is_encoded_as_continuation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);script=self.fixture(root)
            text='Recover this transaction using these numbered instructions.\n1. Record the failure.\n2. Verify the final state.'
            result=subprocess.run(['bash',str(script),text],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            content=(root/'rules/standing-lessons.md').read_text()
            self.assertIn('\n    1. Record the failure.',content)
            self.assertIn('\n    2. Verify the final state.',content)
            spec=importlib.util.spec_from_file_location('b7_lesson_digest',ROOT/'sup/lessons-digest.py')
            digest=importlib.util.module_from_spec(spec);spec.loader.exec_module(digest)
            self.assertEqual([line.split('.',1)[0] for line in digest.digest(content).splitlines() if line[:1].isdigit()],['1','2'])
            spec=importlib.util.spec_from_file_location('b7_lesson_health',ROOT/'sup/health_invariants.py')
            health=importlib.util.module_from_spec(spec);spec.loader.exec_module(health)
            self.assertEqual(health.bad_lessons(content),[])
            # A duplicate top-level entry is still corruption, not a body list.
            with (root/'rules/standing-lessons.md').open('a') as f:f.write('\n2. An illegal duplicate top-level lesson with enough detail.\n')
            result=subprocess.run(['bash',str(script),'Another legitimate lesson with enough detail for the writer.'],capture_output=True,text=True)
            self.assertNotEqual(result.returncode,0)


if __name__=='__main__':unittest.main()
