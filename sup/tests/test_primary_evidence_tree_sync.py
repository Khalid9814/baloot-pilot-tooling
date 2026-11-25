"""Primary evidence transfer members are part of both snapshot inventories."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sup'))
from repair_projection.central_snapshot import member_names


class PrimaryEvidenceTreeSync(unittest.TestCase):
    def test_index_and_indexed_tuple_members_are_named(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            artifact = root / 'evidence' / '123' / ('a' * 40) / 'run-1'
            artifact.mkdir(parents=True)
            (artifact / 'transcript.md').write_bytes(b'transcript')
            (artifact / 'identity.json').write_bytes(b'{}')
            names = set(member_names(root, '123'))
            self.assertIn('evidence/123/index.json', names)
            self.assertIn(f'evidence/123/{"a" * 40}/run-1/transcript.md', names)
            self.assertIn(f'evidence/123/{"a" * 40}/run-1/identity.json', names)


if __name__ == '__main__':
    unittest.main()
