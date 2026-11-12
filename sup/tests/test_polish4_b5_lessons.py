"""Lesson journal integrity, refusal and exact append-only crash recovery."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from sup.tests import test_audit8_b10_lessons as fixture

TEXT = fixture.TEXT


class Journal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.script, self.lessons, self.queue = fixture.LessonAppend().fixture(Path(self.tmp.name))
        self.pending = self.lessons.parent/'.standing-lessons.pending'

    def invoke(self, *args):
        return subprocess.run(['bash', str(self.script), *(args or (TEXT,))], capture_output=True, text=True, timeout=10)

    def stage(self):
        before = self.lessons.read_text()
        self.queue.rmdir()
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertTrue(self.pending.is_file())
        record = json.loads(self.pending.read_text())
        self.lessons.write_text(before)  # crash before the first publication
        self.queue.mkdir()
        return record

    def test_G115_unrelated_after_cannot_replace_append_only_history(self):
        record = self.stage()
        before = self.lessons.read_bytes()
        record['after'] = '2. History silently replaced by an unrelated journal payload.\n'
        # Even an internally rehashed journal must prove the exact append.
        if record['version'] != 1:
            record['id'] = hashlib.sha256(json.dumps({k:v for k,v in record.items() if k != 'id'},
                sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
        self.pending.write_text(json.dumps(record))
        result = self.invoke()
        self.assertNotEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertEqual(self.lessons.read_bytes(), before)
        self.assertTrue(self.pending.is_file()); self.assertFalse(list(self.queue.iterdir()))

    def test_G115_valid_journal_recovery_and_bad_fields_have_behavioral_pairs(self):
        original = self.stage()
        before = self.lessons.read_bytes()
        for field, value in (('id', '0'*64), ('number', 9), ('mode', 0o777), ('text', 'short')):
            record = dict(original); record[field] = value
            self.pending.write_text(json.dumps(record))
            self.assertNotEqual(self.invoke().returncode, 0, field)
            self.assertEqual(self.lessons.read_bytes(), before)
            self.assertTrue(self.pending.is_file()); self.assertFalse(list(self.queue.iterdir()))
        self.pending.write_text('{bad JSON')
        self.assertNotEqual(self.invoke().returncode, 0)
        self.assertEqual(self.lessons.read_bytes(), before)
        self.pending.write_text(json.dumps(original))
        result = self.invoke(); self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.lessons.read_bytes().startswith(before))
        self.assertEqual(self.lessons.read_text().count(TEXT), 1)
        self.assertEqual(len(list(self.queue.glob('*.cmd'))), 1)
        self.assertFalse(self.pending.exists())

    def test_G118_lesson_cli_rejects_wrong_arity_short_and_numeric_text(self):
        before = self.lessons.read_bytes()
        for args in ((TEXT, 'extra'), ('short',), ('1'*45,)):
            result = self.invoke(*args)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertIn('refus' if len(args) == 1 else 'usage', result.stderr)
            self.assertEqual(self.lessons.read_bytes(), before)
            self.assertFalse(list(self.queue.iterdir()))
        self.assertEqual(self.invoke().returncode, 0)


if __name__ == '__main__': unittest.main()
