"""Primary evidence tree API stays outside the legacy producer helpers."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
import primary_evidence


class PrimaryEvidenceSeparation(unittest.TestCase):
    def test_publish_and_resolve_round_trip(self):
        with tempfile.TemporaryDirectory() as temporary:
            raw = b'passing gate transcript\n'
            ref = primary_evidence.publish(temporary, 123, 'a' * 40, 'run-1', raw)
            result = primary_evidence.resolve(temporary, 123, 'a' * 40, 'run-1')
            self.assertEqual(result['transcript'], raw)
            self.assertEqual(ref, result['reference'])
            self.assertEqual(result['identity']['sha256'], hashlib.sha256(raw).hexdigest())
            self.assertEqual((Path(temporary) / 'evidence-123.md').read_bytes(), raw)


if __name__ == '__main__':
    unittest.main()
