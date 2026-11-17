"""Retained child output counts lines in one pass across chunk boundaries."""
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from sup.plan_remedy_parts.child_output import retain


class ChildOutputRetention(unittest.TestCase):
    def test_line_count_handles_empty_unterminated_and_chunk_boundary_data(self):
        values=(b'',b'one',b'one\n',b'one\ntwo',b'a'*65535+b'\n'+b'b'*65536+b'\nc')
        expected=(0,1,1,2,3)
        with tempfile.TemporaryDirectory() as directory:
            state=Path(directory)
            for raw,lines in zip(values,expected):
                with self.subTest(size=len(raw),lines=lines):
                    evidence,_=retain(state,io.BytesIO(raw))
                    artifact=state/evidence['path']
                    self.assertEqual(evidence['lines'],lines)
                    self.assertEqual(evidence['bytes'],len(raw))
                    self.assertEqual(evidence['sha256'],hashlib.sha256(raw).hexdigest())
                    self.assertEqual(artifact.read_bytes(),raw)


if __name__=='__main__':unittest.main()
