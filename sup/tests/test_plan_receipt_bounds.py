import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import plan_receipt
import plan_legacy_receipt
from sup.tests.test_plan_enforcement import PN


class SnapshotTests(unittest.TestCase):
    def test_snapshot_passed_to_json_without_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";p.write_bytes(b"{}")
            capture=plan_receipt.snapshot
            def replace_after_capture(path):
                raw=capture(path);p.write_bytes(b"[]")
                return raw
            with patch.object(plan_receipt,"snapshot",side_effect=replace_after_capture) as snap:
                result=PN.verify_receipt(p,[])
            self.assertEqual(snap.call_count,1)
            self.assertIn("receipt is not FINAL",result)
            self.assertNotIn("receipt root must be an object",result)

    def test_snapshot_passed_to_legacy_without_reopen(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt"
            p.write_text("STATUS: FINAL\\nPILOT_COMMIT: 1234567\\nINDEPENDENT_REVIEWER: reviewer\\n")
            capture=plan_receipt.snapshot
            def replace_after_capture(path):
                raw=capture(path);p.write_text("STATUS: DRAFT\\n")
                return raw
            with patch.object(plan_receipt,"snapshot",side_effect=replace_after_capture) as snap:
                result=PN.verify_receipt(p,[])
            self.assertEqual(snap.call_count,1)
            self.assertNotIn("receipt is not FINAL",result)

    def test_snapshot_rejects_oversize(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";p.write_bytes(b"x"*(plan_receipt.RECEIPT_BYTES+1))
            with self.assertRaisesRegex(ValueError,"^receipt exceeds byte limit$"):
                plan_receipt.snapshot(p)

    def test_snapshot_accepts_exact_cap(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";p.write_bytes(b"x"*plan_receipt.RECEIPT_BYTES)
            self.assertEqual(len(plan_receipt.snapshot(p)),plan_receipt.RECEIPT_BYTES)

    def test_symlink_receipt_refused(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);target=root/"target";target.write_bytes(b"ok")
            link=root/"receipt";link.symlink_to(target)
            with self.assertRaisesRegex(ValueError,"^receipt must be a bounded regular file$"):
                plan_receipt.snapshot(link)

    def test_directory_receipt_refused(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaisesRegex(ValueError,"^receipt must be a bounded regular file$"):
                plan_receipt.snapshot(td)

    def test_fifo_receipt_refused_without_writer(self):
        if not hasattr(os,"mkfifo"):self.skipTest("FIFO unavailable")
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";os.mkfifo(p)
            with self.assertRaisesRegex(ValueError,"^receipt must be a bounded regular file$"):
                plan_receipt.snapshot(p)

    def test_legacy_reader_uses_supplied_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";p.write_text("STATUS: DRAFT\n")
            raw=b"STATUS: FINAL\n"
            with patch.object(plan_receipt,"snapshot",side_effect=AssertionError("reopened")):
                result=plan_legacy_receipt.verify_receipt(p,[],[],raw=raw)
            self.assertNotIn("receipt unreadable"," ".join(result))

    def test_legacy_reader_rejects_oversize(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"receipt";p.write_bytes(b"x"*(plan_receipt.RECEIPT_BYTES+1))
            self.assertEqual(plan_legacy_receipt.verify_receipt(p,[],[]),
                             ["receipt unreadable: receipt exceeds byte limit"])

    def test_deep_json_is_a_named_refusal(self):
        with self.assertRaisesRegex(ValueError,"^receipt JSON is too deeply nested$"):
            plan_receipt._json(("{\"a\":"*100000+"0"+"}"*100000).encode(),"receipt")


if __name__=="__main__":unittest.main()
