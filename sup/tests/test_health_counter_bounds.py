"""Bounds and decoding behavior for persisted health counters."""
import json
import os
import tempfile
import threading
import unittest
from pathlib import Path

from sup.health_invariants import DeadlineHistory
from sup.repair_lifecycle import records


LIMIT = 1024 * 1024


class HealthCounterBoundsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_record(self, name, value):
        path = self.root / name
        path.write_bytes(json.dumps(value).encode('utf-8'))
        return path

    def assert_repaired(self, history, path):
        self.assertEqual(history.finish('detector', True), 1)
        self.assertEqual(json.loads(path.read_text()), {'detector': 1})

    def test_missing_counter_file_is_empty_and_healthy(self):
        path = self.root / 'missing.json'
        history = DeadlineHistory(path)
        self.assertFalse(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assertEqual(history.finish('detector', True), 1)
        self.assertEqual(json.loads(path.read_text()), {'detector': 1})

    def test_empty_counter_record_is_healthy(self):
        path = self.write_record('empty.json', {})
        history = DeadlineHistory(path)
        self.assertFalse(history.corrupt)
        self.assertEqual(history.counts, {})

    def test_exact_cap_counter_document_is_accepted(self):
        encoded = json.dumps({'detector': 2}).encode('utf-8')
        path = self.root / 'exact.json'
        path.write_bytes(encoded + b' ' * (LIMIT - len(encoded)))
        history = DeadlineHistory(path)
        self.assertFalse(history.corrupt)
        self.assertEqual(history.counts, {'detector': 2})

    def test_oversized_counter_file_is_corrupt_without_loading_it(self):
        encoded = json.dumps({'detector': 2}).encode('utf-8')
        path = self.root / 'oversized.json'
        path.write_bytes(encoded + b' ' * (LIMIT + 1 - len(encoded)))
        with self.assertRaises(ValueError) as error:
            records.read(path, LIMIT, missing=None)
        self.assertEqual(
            str(error.exception),
            'regular bounded repair record required: ' + path.name,
        )
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assert_repaired(history, path)

    def test_symlink_counter_file_is_corrupt(self):
        target = self.write_record('target.json', {'detector': 2})
        path = self.root / 'link.json'
        path.symlink_to(target)
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assert_repaired(history, path)

    def test_dangling_symlink_counter_file_is_corrupt(self):
        path = self.root / 'dangling.json'
        path.symlink_to(self.root / 'missing-target.json')
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assert_repaired(history, path)

    def test_directory_counter_path_is_corrupt(self):
        path = self.root / 'directory.json'
        path.mkdir()
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})

    def test_fifo_counter_path_is_corrupt_without_blocking(self):
        path = self.root / 'fifo.json'
        os.mkfifo(path)
        results = []
        errors = []

        def read_history():
            try:
                results.append(DeadlineHistory(path))
            except BaseException as error:
                errors.append(error)

        worker = threading.Thread(target=read_history, daemon=True)
        worker.start()
        worker.join(1.5)
        self.assertFalse(worker.is_alive(), 'FIFO counter read blocked')
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 1)
        self.assertTrue(results[0].corrupt)
        self.assertEqual(results[0].counts, {})

    def test_utf16_counter_file_is_corrupt(self):
        path = self.root / 'utf16.json'
        path.write_bytes(json.dumps({'detector': 2}).encode('utf-16'))
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assert_repaired(history, path)

    def test_invalid_utf8_string_and_valid_twin(self):
        valid = json.dumps({'REPLACE_ME': 2}).encode('utf-8')
        path = self.root / 'invalid-utf8.json'
        path.write_bytes(valid.replace(b'REPLACE_ME', b'bad\xffkey'))
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})

        twin = self.root / 'valid-twin.json'
        twin.write_bytes(valid)
        accepted = DeadlineHistory(twin)
        self.assertFalse(accepted.corrupt)
        self.assertEqual(accepted.counts, {'REPLACE_ME': 2})

    def test_array_root_is_corrupt(self):
        path = self.root / 'array.json'
        path.write_bytes(b'[1]')
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})

    def test_null_root_is_corrupt(self):
        path = self.root / 'null.json'
        path.write_bytes(b'null')
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})

    def test_deep_counter_json_is_corrupt(self):
        path = self.root / 'deep.json'
        path.write_text('[' * 100000)
        history = DeadlineHistory(path)
        self.assertTrue(history.corrupt)
        self.assertEqual(history.counts, {})
        self.assert_repaired(history, path)


if __name__ == '__main__':
    unittest.main()
