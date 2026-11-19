"""Ledger identity, count, pending and immutable publication regressions."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from sup.review_batch.findings import build_ledger, parse_findings, publish_ledger

HEAD = "a" * 40


def inputs():
    return [
        {"kind": "pre_review", "source_id": "review-batch-7-" + HEAD + ".pre", "data": b"P1 finding\n"},
        {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "data": b"no issue\n"},
        {"kind": "cloud_review", "source_id": "review-comment:101", "data": b"P1 first\n"},
        {"kind": "cloud_review", "source_id": "review-comment:102", "data": b"ordinary text\n"},
        {"kind": "codex_inline", "source_id": "inline-comment:201", "data": b"P1 third\n"},
    ]


def ledger_rows(raw):
    return json.loads(raw)["sources"]


class FindingsLedger(unittest.TestCase):
    def test_identity_is_head_bound_and_duplicate_rejected(self):
        data = inputs()
        raw = build_ledger("run-1", HEAD, data)
        ledger = json.loads(raw)
        self.assertEqual(ledger["reviewed_head_sha"], HEAD)
        self.assertTrue(all(row["reviewed_head_sha"] == HEAD for row in ledger["sources"]))
        data.append(dict(data[2]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build_ledger("run-1", HEAD, data)
        data = inputs()
        data[0]["source_id"] = "sup/review-batch.sh"
        with self.assertRaisesRegex(ValueError, "stable"):
            build_ledger("run-1", HEAD, data)
        for kind, index in (("cloud_review", 2), ("codex_inline", 4)):
            data = inputs(); data[index]["source_id"] = "wrong-prefix:1"
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "source ID"): build_ledger("run-1", HEAD, data)
        with self.assertRaisesRegex(ValueError, "reviewed head"): build_ledger("run-1", "not-a-head", inputs())

    def test_distinct_cloud_comments_on_same_head_do_not_collide(self):
        rows = ledger_rows(build_ledger("run-1", HEAD, inputs()))
        ids = [row["source_id"] for row in rows if row["source_kind"] == "cloud_review"]
        self.assertEqual(ids, ["review-comment:101", "review-comment:102"])
        self.assertEqual([row["reviewed_head_sha"] for row in rows], [HEAD] * len(rows))

    def test_raw_record_and_parsed_finding_counts_are_independent(self):
        data = inputs()
        rows = ledger_rows(build_ledger("run-1", HEAD, data))
        cloud = [row for row in rows if row["source_kind"] == "cloud_review"]
        self.assertEqual(sum(row["records_fetched"] for row in cloud), 2)
        self.assertEqual(sum(row["findings_parsed"] for row in cloud), 1)
        data[2]["data"] = b"P1 one\nP2 two\nP3 three\n"
        rows = ledger_rows(build_ledger("run-1", HEAD, data))
        cloud = [row for row in rows if row["source_kind"] == "cloud_review"]
        self.assertEqual(sum(row["records_fetched"] for row in cloud), 2)
        self.assertEqual(sum(row["findings_parsed"] for row in cloud), 3)

    def test_unavailable_source_is_pending_with_reason(self):
        for reason in ("absent", "timeout", "fetch failed"):
            with self.subTest(reason=reason):
                data = inputs()
                data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "reason": reason}
                row = next(row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                           if row["source_kind"] == "luna")
                self.assertEqual(row["status"], "pending"); self.assertEqual(row["reviewed_head_sha"], HEAD); self.assertTrue(row["reason"])
                self.assertEqual(row["records_fetched"], 0)
        data = inputs()
        data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "data": b"\xff", "reason": "fetch returned malformed response"}
        row = next(row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                   if row["source_kind"] == "luna")
        self.assertEqual(row["status"], "pending")
        self.assertIn("malformed response", row["reason"])
        self.assertEqual(row["records_fetched"], 1)
        self.assertEqual(row["raw_sha256"], hashlib.sha256(b"\xff").hexdigest())

    def test_empty_reason_and_missing_descriptor_payload_are_rejected(self):
        data = inputs()
        data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "reason": ""}
        with self.assertRaisesRegex(ValueError, "reason"):
            build_ledger("run-1", HEAD, data)
        data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna"}
        with self.assertRaisesRegex(ValueError, "without reason"):
            build_ledger("run-1", HEAD, data)

    def test_malformed_findings_bytes_become_pending(self):
        with self.assertRaisesRegex(ValueError, "malformed UTF-8"):
            parse_findings(b"\xff")
        data = inputs()
        data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "data": b"\xff"}
        row = next(row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                   if row["source_kind"] == "luna")
        self.assertEqual(row["status"], "pending")
        self.assertIn("malformed response", row["reason"])

    def test_ledger_is_write_once_on_collision(self):
        with tempfile.TemporaryDirectory() as directory:
            path = publish_ledger(directory, "run-1", HEAD, inputs())
            before = path.read_bytes()
            inode = path.stat().st_ino
            changed = inputs()
            changed[0]["data"] = b"changed\n"
            with self.assertRaisesRegex(ValueError, "collision"):
                publish_ledger(directory, "run-1", HEAD, changed)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(path.stat().st_ino, inode)
            path.unlink(); target = Path(directory) / "target"; target.write_bytes(build_ledger("run-1", HEAD, changed)); path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "collision"): publish_ledger(directory, "run-1", HEAD, changed)
            self.assertEqual(target.read_bytes(), build_ledger("run-1", HEAD, changed)); self.assertTrue(path.is_symlink())

    def test_run_requires_each_source_kind(self):
        data = [row for row in inputs() if row["kind"] != "codex_inline"]
        with self.assertRaisesRegex(ValueError, "each source kind"):
            build_ledger("run-1", HEAD, data)

    def test_run_id_cannot_escape_state_directory(self):
        for run_id in ("", "part/run", "..", "run..suffix", "bad\x00run"):
            with self.subTest(run_id=run_id):
                with self.assertRaisesRegex(ValueError, "invalid run"): build_ledger(run_id, HEAD, inputs())

    def test_pending_comment_source_may_have_no_comment_id(self):
        for kind, index in (("cloud_review", 2), ("codex_inline", 4)):
            with self.subTest(kind=kind):
                data = inputs()
                reason = "no " + kind + " records"
                data[index] = {"kind": kind, "source_id": "unavailable:" + kind, "reason": reason}
                row = next(row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                           if row["source_id"] == "unavailable:" + kind)
                self.assertEqual(row["status"], "pending")
                self.assertEqual(row["reason"], reason)


if __name__ == "__main__":
    unittest.main()
