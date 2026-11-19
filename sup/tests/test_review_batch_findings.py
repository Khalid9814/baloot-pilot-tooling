"""Ledger identity, count, pending and immutable publication regressions."""
import hashlib
import json
import builtins
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from sup.review_batch.findings import build_ledger, parse_findings, publish_ledger

HEAD = "a" * 40
def inputs():
    rows = (("pre_review", "review-batch-7-" + HEAD + ".pre", b"P1 finding\n"), ("luna", "review-batch-7-" + HEAD + ".luna", b"no issue\n"),
            ("cloud_review", "review-comment:101", b"P1 first\n"), ("cloud_review", "review-comment:102", b"ordinary text\n"), ("codex_inline", "inline-comment:201", b"P1 third\n"))
    return [dict(kind=kind, source_id=source_id, data=data) for kind, source_id, data in rows]


def ledger_rows(raw):
    return json.loads(raw)["sources"]


def source(kind, payload=None, reason=None, source_id=None):
    data = inputs()
    source = next(row for row in data if row["kind"] == kind)
    if payload is None: source.pop("data")
    else: source["data"] = payload
    if reason is not None: source["reason"] = reason
    if source_id is not None: source["source_id"] = source_id
    rows = ledger_rows(build_ledger("run-1", HEAD, data))
    return next(row for row in rows if row["source_kind"] == kind and (source_id is None or row["source_id"] == source_id))


class FindingsLedger(unittest.TestCase):
    def test_real_cloud_fixture_counts_one_finding(self):
        import runpy
        cloud = runpy.run_path(str(Path(__file__).with_name("test_audit8_b2_cloud.py")))["Cloud"]("test_f128_shadow_has_no_state_or_child_effects")
        self.assertEqual(parse_findings(cloud.comment()["body"].encode(), "cloud_review"), 1)

    def test_identity_is_head_bound_and_duplicate_rejected(self):
        data = inputs()
        ledger = json.loads(build_ledger("run-1", HEAD, data))
        self.assertEqual((ledger["reviewed_head_sha"], all(row["reviewed_head_sha"] == HEAD for row in ledger["sources"])), (HEAD, True))
        data.append(dict(data[2]))
        with self.assertRaisesRegex(ValueError, "duplicate"): build_ledger("run-1", HEAD, data)
        cases = (("pre_review", 0, "sup/review-batch.sh", "stable"), ("cloud_review", 2, "wrong-prefix:1", "source ID"), ("codex_inline", 4, "wrong-prefix:1", "source ID"))
        for kind, index, source_id, error in cases:
            data = inputs()
            data[index]["source_id"] = source_id
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, error): build_ledger("run-1", HEAD, data)
        with self.assertRaisesRegex(ValueError, "reviewed head"): build_ledger("run-1", "not-a-head", inputs())
        rows = ledger_rows(build_ledger("run-1", HEAD, inputs()))
        ids = [row["source_id"] for row in rows if row["source_kind"] == "cloud_review"]
        self.assertEqual((ids, [row["reviewed_head_sha"] for row in rows]), (["review-comment:101", "review-comment:102"], [HEAD] * len(rows)))
    def test_finding_counts_and_structured_cloud_validation(self):
        for payload, expected in ((b"P1 first\n", 1), (b"P1 one\nP2 two\nP3 three\n", 3)):
            data = inputs()
            data[2]["data"] = payload
            cloud = [row for row in ledger_rows(build_ledger("run-1", HEAD, data)) if row["source_kind"] == "cloud_review"]
            with self.subTest(expected=expected):
                self.assertEqual((sum(row["records_fetched"] for row in cloud), sum(row["findings_parsed"] for row in cloud)), (2, expected))
        cloud = b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
        inline = b'![P1 Badge](https://img.shields.io/badge/P1-high-red)\n## P2: another issue'
        self.assertEqual(parse_findings(cloud, "cloud_review"), 1)
        self.assertEqual(parse_findings(inline, "codex_inline"), 2)
        valid = b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
        row = source("cloud_review", payload=valid)
        self.assertEqual((row["status"], row["findings_parsed"]), ("complete", 1))
        for kind, payload in (("pre_review", valid), ("cloud_review", b"CHANGES REQUESTED\n"),
                ("cloud_review", b"REVIEW-FINDINGS: []\n"),
                ("cloud_review", b'REVIEW-FINDINGS: [{"line":1,"reason":"x","extra":true}]\n')):
            with self.subTest(kind=kind, payload=payload):
                self.assertEqual(source(kind, payload=payload)["status"], "pending")
        def import_without_jsonschema(name, *args, **kwargs):
            if name == "jsonschema":
                raise ImportError("simulated missing validator")
            return original_import(name, *args, **kwargs)

        original_import = builtins.__import__
        with patch("builtins.__import__", side_effect=import_without_jsonschema):
            row = source("cloud_review", payload=b'REVIEW-FINDINGS: [{"line":1,"reason":"x"}]\n')
        self.assertEqual((row["status"], row["reason"], row["findings_parsed"]), ("pending", "schema validator unavailable", 0))
    def test_pending_sources_and_malformed_responses(self):
        for reason in ("absent", "timeout", "fetch failed"):
            with self.subTest(reason=reason):
                row = source("luna", reason=reason)
                self.assertEqual((row["status"], row["reviewed_head_sha"], bool(row["reason"]), row["records_fetched"]), ("pending", HEAD, True, 0))
        row = source("luna", b"\xff", "fetch returned malformed response")
        self.assertEqual((row["status"], "malformed response" in row["reason"], row["records_fetched"]), ("pending", True, 1))
        self.assertEqual(row["raw_sha256"], hashlib.sha256(b"\xff").hexdigest())
        for payload, error in (({"reason": ""}, "reason"), ({}, "without reason")):
            data = inputs()
            data[1] = {"kind": "luna", "source_id": "review-batch-7-" + HEAD + ".luna", **payload}
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error): build_ledger("run-1", HEAD, data)
        data = [row for row in inputs() if row["kind"] != "codex_inline"]
        with self.assertRaisesRegex(ValueError, "each source kind"): build_ledger("run-1", HEAD, data)
        with self.assertRaisesRegex(ValueError, "malformed UTF-8"): parse_findings(b"\xff")
        for kind, payload in (("luna", b"\xff"), ("cloud_review", b"CHANGES REQUESTED\nREVIEW-FINDINGS: [{bad json}]\n")):
            row = source(kind, payload=payload)
            with self.subTest(kind=kind):
                self.assertEqual((row["status"], "malformed response" in row["reason"], row["records_fetched"]), ("pending", True, 1))
                if payload == b"\xff":
                    self.assertEqual(row["raw_sha256"], hashlib.sha256(payload).hexdigest())
    def test_collision_run_ids_and_pending_comments(self):
        with tempfile.TemporaryDirectory() as directory:
            path = publish_ledger(directory, "run-1", HEAD, inputs())
            before = path.read_bytes()
            inode = path.stat().st_ino
            changed = inputs()
            changed[0]["data"] = b"changed\n"
            with self.assertRaisesRegex(ValueError, "collision"): publish_ledger(directory, "run-1", HEAD, changed)
            self.assertEqual(path.read_bytes(), before)
            self.assertEqual(path.stat().st_ino, inode)
            path.unlink()
            target = Path(directory) / "target"
            target.write_bytes(build_ledger("run-1", HEAD, changed))
            path.symlink_to(target)
            with self.assertRaisesRegex(ValueError, "collision"): publish_ledger(directory, "run-1", HEAD, changed)
            self.assertEqual((target.read_bytes(), path.is_symlink()), (build_ledger("run-1", HEAD, changed), True))
        for run_id in ("", "part/run", "..", "run..suffix", "bad\x00run"):
            with self.subTest(run_id=run_id), self.assertRaisesRegex(ValueError, "invalid run"): build_ledger(run_id, HEAD, inputs())
        for kind in ("cloud_review", "codex_inline"):
            with self.subTest(kind=kind):
                reason = f"no {kind} records"
                source_id = "unavailable:" + kind
                row = source(kind, reason=reason, source_id=source_id)
                for field, value in (("status", "pending"), ("reason", reason)):
                    self.assertEqual(row[field], value)

if __name__ == "__main__":
    unittest.main()
