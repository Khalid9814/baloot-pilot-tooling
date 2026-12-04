"""Owner delivery alerts are durable, complete atomic records."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import owner_record
from owner_delivery import ask


class AlertAtomicTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.q = SimpleNamespace(root=self.root)
        self.path = self.root / "enforcement-question-alert.json"

    def tearDown(self):
        self.temp.cleanup()

    def test_direct_write_interruption_exposes_partial_json(self):
        def interrupted_write(_path, content, *args, **kwargs):
            self.path.write_bytes(content[:16].encode("utf-8"))
            raise OSError("interrupted")

        with patch.object(Path, "write_text", new=interrupted_write):
            ask.alert(self.q, ask.FAILED)
        self.assertEqual(json.loads(self.path.read_bytes()), {"severity": "CRIT", "reason": ask.FAILED})

    def test_interruption_error_is_not_swallowed(self):
        self.path.write_bytes(b"prior alert\n")
        with patch.object(Path, "replace", side_effect=OSError("interrupted")):
            with self.assertRaisesRegex(OSError, "interrupted"):
                ask.alert(self.q, ask.FAILED)
        self.assertEqual(self.path.read_bytes(), b"prior alert\n")

    def test_interrupted_temporary_file_is_removed(self):
        with patch.object(Path, "replace", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                ask.alert(self.q, ask.FAILED)
        self.assertEqual(list(self.root.glob(".owner-*")), [])

    def test_alert_file_mode_is_private(self):
        ask.alert(self.q, "ordinary")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_existing_symlink_refuses_without_changing_target(self):
        target = self.root / "target"
        target.write_bytes(b"keep")
        self.path.symlink_to(target)
        with self.assertRaises(ValueError) as caught:
            ask.alert(self.q, ask.FAILED)
        self.assertEqual(str(caught.exception), "symlinked owner state")
        self.assertEqual(target.read_bytes(), b"keep")

    def test_dangling_symlink_refuses_and_preserves_link(self):
        target = self.root / "missing"
        self.path.symlink_to(target)
        with self.assertRaises(ValueError) as caught:
            ask.alert(self.q, ask.FAILED)
        self.assertEqual(str(caught.exception), "symlinked owner state")
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(os.readlink(self.path), str(target))

    def test_failed_alert_is_crit(self):
        ask.alert(self.q, ask.FAILED)
        self.assertEqual(json.loads(self.path.read_text())["severity"], "CRIT")

    def test_uncertain_alert_is_crit(self):
        ask.alert(self.q, ask.UNCERTAIN)
        self.assertEqual(json.loads(self.path.read_text())["severity"], "CRIT")

    def test_other_status_is_warn(self):
        ask.alert(self.q, "ordinary")
        self.assertEqual(json.loads(self.path.read_text())["severity"], "WARN")

    def test_alert_field_is_present(self):
        ask.alert(self.q, "ordinary")
        self.assertEqual(set(json.loads(self.path.read_text())), {"severity", "reason"})

    def test_alert_value_is_preserved(self):
        ask.alert(self.q, "ordinary reason")
        self.assertEqual(json.loads(self.path.read_text())["reason"], "ordinary reason")

    def test_alert_final_newline_is_preserved(self):
        ask.alert(self.q, "ordinary")
        self.assertTrue(self.path.read_bytes().endswith(b"\n"))

    def test_directory_sync_error_propagates_after_replace(self):
        with patch.object(owner_record, "syncdir", side_effect=OSError("directory sync")):
            with self.assertRaisesRegex(OSError, "directory sync"):
                ask.alert(self.q, "replacement")
        self.assertEqual(json.loads(self.path.read_bytes())["reason"], "replacement")

    def test_directory_sync_failure_leaves_complete_json(self):
        with patch.object(owner_record, "syncdir", side_effect=OSError("directory sync")):
            with self.assertRaises(OSError):
                ask.alert(self.q, "complete")
        self.assertEqual(json.loads(self.path.read_bytes()), {"severity": "WARN", "reason": "complete"})

    def test_alert_symlink_raises_uncaught_value_error(self):
        target = self.root / "target"
        target.write_bytes(b"keep")
        self.path.symlink_to(target)
        data = {"active": {"kind": "MERGE-APPROVAL", "pr": 7, "head": "a" * 40,
                           "delivery": {"channel": "ask", "ask": {"status": ask.FAILED}}}}
        q = SimpleNamespace(root=self.root, transaction=lambda: nullcontext(), load=lambda: data,
                            expire=lambda _data: False)
        lock = nullcontext(lambda: None)
        with patch("owner_requests._delivery_merge_lock", return_value=lock):
            with self.assertRaises(ValueError) as caught:
                ask.deliver_if_ask(q, revalidate=False)
        self.assertEqual(str(caught.exception), "symlinked owner state")
        self.assertEqual(target.read_bytes(), b"keep")

    def test_successful_alert_replaces_prior_alert(self):
        self.path.write_bytes(b"stale")
        self.path.chmod(0o640)
        ask.alert(self.q, "fresh")
        self.assertEqual(json.loads(self.path.read_bytes())["reason"], "fresh")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
