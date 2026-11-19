"""Ledger identity, count, pending and immutable publication regressions."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from sup.review_batch.findings import build_ledger, parse_findings, publish_ledger

HEAD = "a" * 40


def inputs():
    rows = (("pre_review", "review-batch-7-" + HEAD + ".pre", b"P1 finding\n"),
            ("luna", "review-batch-7-" + HEAD + ".luna", b"no issue\n"),
            ("cloud_review", "review-comment:101", b"P1 first\n"),
            ("cloud_review", "review-comment:102", b"ordinary text\n"),
            ("codex_inline", "inline-comment:201", b"P1 third\n"))
    return [dict(kind=kind, source_id=source_id, data=data) for kind, source_id, data in rows]


def ledger_rows(raw):
    return json.loads(raw)["sources"]


def source_row(data, kind):
    return next(row for row in ledger_rows(build_ledger("run-1", HEAD, data)) if row["source_kind"] == kind)


class FindingsLedger(unittest.TestCase):
    def test_identity_is_head_bound_and_duplicate_rejected(self):
        data = inputs()
        raw = build_ledger("run-1", HEAD, data)
        ledger = json.loads(raw)
        self.assertEqual((ledger["reviewed_head_sha"], all(row["reviewed_head_sha"] == HEAD for row in ledger["sources"])), (HEAD, True))
        data.append(dict(data[2]))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build_ledger("run-1", HEAD, data)
        for kind, index, source_id, error in (
                ("pre_review", 0, "sup/review-batch.sh", "stable"),
                ("cloud_review", 2, "wrong-prefix:1", "source ID"),
                ("codex_inline", 4, "wrong-prefix:1", "source ID")):
            data = inputs()
            data[index]["source_id"] = source_id
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, error): build_ledger("run-1", HEAD, data)
        with self.assertRaisesRegex(ValueError, "reviewed head"):
            build_ledger("run-1", "not-a-head", inputs())
        rows = ledger_rows(build_ledger("run-1", HEAD, inputs()))
        ids = [row["source_id"] for row in rows if row["source_kind"] == "cloud_review"]
        self.assertEqual((ids, [row["reviewed_head_sha"] for row in rows]),
                         (["review-comment:101", "review-comment:102"], [HEAD] * len(rows)))
    def test_raw_record_and_parsed_finding_counts_are_independent(self):
        for payload, expected in ((b"P1 first\n", 1), (b"P1 one\nP2 two\nP3 three\n", 3)):
            data = inputs()
            data[2]["data"] = payload
            cloud = [row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                     if row["source_kind"] == "cloud_review"]
            with self.subTest(expected=expected):
                self.assertEqual((sum(row["records_fetched"] for row in cloud),
                                  sum(row["findings_parsed"] for row in cloud)), (2, expected))

        cloud = b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
        inline = b'![P1 Badge](https://img.shields.io/badge/P1-high-red)\n## P2: another issue'
        self.assertEqual(parse_findings(cloud, "cloud_review"), 1)
        self.assertEqual(parse_findings(inline, "codex_inline"), 2)
    def test_unavailable_source_is_pending_with_reason(self):
        for reason in ("absent", "timeout", "fetch failed"):
            with self.subTest(reason=reason):
                data = inputs()
                data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "reason": reason}
                row = source_row(data, "luna")
                self.assertEqual((row["status"], row["reviewed_head_sha"], bool(row["reason"]),
                                  row["records_fetched"]), ("pending", HEAD, True, 0))
        data = inputs()
        data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", "data": b"\xff", "reason": "fetch returned malformed response"}
        row = source_row(data, "luna")
        self.assertEqual((row["status"], "malformed response" in row["reason"], row["records_fetched"]),
                         ("pending", True, 1))
        self.assertEqual(row["raw_sha256"], hashlib.sha256(b"\xff").hexdigest())
    def test_source_validation_and_malformed_responses(self):
        for payload, error in (({"reason": ""}, "reason"), ({}, "without reason")):
            data = inputs()
            data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", **payload}
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error): build_ledger("run-1", HEAD, data)
        data = [row for row in inputs() if row["kind"] != "codex_inline"]
        with self.assertRaisesRegex(ValueError, "each source kind"):
            build_ledger("run-1", HEAD, data)

        with self.assertRaisesRegex(ValueError, "malformed UTF-8"):
            parse_findings(b"\xff")
        for kind, index, payload in (("luna", 1, b"\xff"),
                ("cloud_review", 2, b"CHANGES REQUESTED\nREVIEW-FINDINGS: [{bad json}]\n")):
            data = inputs()
            data[index]["data"] = payload
            row = source_row(data, kind)
            with self.subTest(kind=kind):
                self.assertEqual((row["status"], "malformed response" in row["reason"],
                                  row["records_fetched"]), ("pending", True, 1))
                if payload == b"\xff":
                    self.assertEqual(row["raw_sha256"], hashlib.sha256(payload).hexdigest())
    def test_collision_run_ids_and_pending_comments(self):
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
            path.unlink()
            target = Path(directory) / "target"
            target.write_bytes(build_ledger("run-1", HEAD, changed))
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "collision"):
                publish_ledger(directory, "run-1", HEAD, changed)
            self.assertEqual((target.read_bytes(), path.is_symlink()),
                             (build_ledger("run-1", HEAD, changed), True))

        for run_id in ("", "part/run", "..", "run..suffix", "bad\x00run"):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, "invalid run"): build_ledger(run_id, HEAD, inputs())
        for kind, index in (("cloud_review", 2), ("codex_inline", 4)):
            with self.subTest(kind=kind):
                data = inputs()
                reason = f"no {kind} records"
                source_id = "unavailable:" + kind
                data[index] = {"kind": kind, "source_id": source_id, "reason": reason}
                row = next(row for row in ledger_rows(build_ledger("run-1", HEAD, data))
                           if row["source_id"] == source_id)
                for field, value in (("status", "pending"), ("reason", reason)):
                    self.assertEqual(row[field], value)


if __name__ == "__main__":
    unittest.main()
