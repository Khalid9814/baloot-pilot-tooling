import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agreement_sources as src


class AgreementSourceSizeBounds(unittest.TestCase):
    def check_read(self, raw, digest):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'source.md').write_bytes(raw)
            with patch.object(src, 'TASKS', root):
                return src.read_tasks('tasks:source.md', digest)

    def test_read_tasks_accepts_exact_source_cap(self):
        raw = b'x' * 32
        with patch.object(src, 'MAX_SOURCE_BYTES', len(raw)):
            self.assertEqual(self.check_read(raw, hashlib.sha256(raw).hexdigest()), raw)

    def test_read_tasks_refuses_over_cap_source(self):
        raw = b'x' * 33
        with patch.object(src, 'MAX_SOURCE_BYTES', len(raw) - 1):
            with self.assertRaisesRegex(ValueError, '^agreement source exceeds MAX_SOURCE_BYTES$') as raised:
                self.check_read(raw, hashlib.sha256(raw).hexdigest())
            self.assertNotEqual(str(raised.exception), 'tasks source sha256 mismatch')

    def test_read_tasks_keeps_digest_mismatch_refusal(self):
        raw = b'in-cap source'
        with patch.object(src, 'MAX_SOURCE_BYTES', len(raw)):
            with self.assertRaisesRegex(ValueError, '^tasks source sha256 mismatch$'):
                self.check_read(raw, '0' * 64)


if __name__ == '__main__':
    unittest.main()
