import json
import unittest

from sup.review_batch.ledger import (
    append_disposition,
    make_findings,
    source_receipt,
    unresolved_delta,
)


HEAD = "a" * 40


class ReviewFindingsLedgerReceiptTests(unittest.TestCase):
    def test_identity_hash_uses_raw_finding_sources_for_meaningful_differences(self):
        def assert_reopens(kind, source_id, before_raw, after_raw):
            before = make_findings("run", HEAD, kind, source_id, before_raw)[0]
            after = make_findings("run", HEAD, kind, source_id, after_raw)[0]
            self.assertNotEqual(before["content_sha256"], after["content_sha256"])
            events = append_disposition([], before["finding_id"], "addressed", "fixed")
            self.assertEqual(unresolved_delta([after], events), [after])

        badge = b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Finding "
        cases = (
            ("inline link URL", b"[e](https://a.test)", b"[e](https://b.test)"),
            ("reference link URL", b"[e][r]\n\n[r]: https://a.test", b"[e][r]\n\n[r]: https://b.test"),
            ("image src", b"![e](https://a.test/old.png)", b"![e](https://a.test/new.png)"),
            ("image title", b'![e](https://a.test/i.png "old")', b'![e](https://a.test/i.png "new")'),
            ("code span", b'`check("a  b")`', b'`check("a b")`'),
            ("fenced code", b"```py\ncheck(\"a  b\")\n```", b"```py\ncheck(\"a b\")\n```"),
            ("autolink", b"<https://a.test>", b"<https://b.test>"),
            ("HTML inline", b"<span>old</span>", b"<span>new</span>"),
            ("emphasis", b"**same words**", b"same words"),
        )
        for label, before, after in cases:
            with self.subTest(difference=label):
                assert_reopens("codex_inline", "source:identity", badge + before + b"\n",
                               badge + after + b"\n")

        for label, before, after in (("numbering", b"1. Same item", b"2. Same item"),
                                     ("code whitespace", b'`check("a  b")`', b'`check("a b")`')):
            with self.subTest(difference=label):
                prefix = b"1. [P1] Finding\n\n   "
                assert_reopens("pre_review", "source:identity", prefix + before + b"\n",
                               prefix + after + b"\n")

        cloud = lambda reason: (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":1,"reason":' +
                                json.dumps(reason).encode() + b'}]\n')
        for before, after in (("[e][r]\n\n[r]: https://a.test", "[e][r]\n\n[r]: https://b.test"),
                              ('check("a  b")', 'check("a b")')):
            with self.subTest(cloud_reason=before):
                assert_reopens("cloud_review", "source:cloud", cloud(before), cloud(after))

    def test_identity_hash_normalizes_crlf_and_terminal_newlines(self):
        lf = b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Finding\n\nDetails\n"
        crlf = lf.replace(b"\n", b"\r\n").rstrip(b"\r\n")
        before = make_findings("run", HEAD, "codex_inline", "source:normalization", lf)[0]
        after = make_findings("run", HEAD, "codex_inline", "source:normalization", crlf)[0]
        self.assertEqual(before["content_sha256"], after["content_sha256"])
        self.assertEqual(before["finding_id"], after["finding_id"])

    def test_complete_receipt_count_is_reconciled_for_every_source_kind(self):
        samples = {
            "pre_review": b"VERDICT: BLOCK\n1. [P1] sup/a.py:4 concrete defect\n",
            "cloud_review": (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
                             b'"reason":"Concrete defect"}]\n'),
            "codex_inline": b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Finding\n",
        }
        for kind, raw in samples.items():
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, "review findings receipt count mismatch"):
                    source_receipt(kind, "source:" + kind, "complete", raw, 0)

    def test_inline_image_destination_edit_changes_identity_and_reopens_finding(self):
        before = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Reproduce with "
            b"![reproduction](https://example.test/old.png)\n")
        after = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Reproduce with "
            b"![reproduction](https://example.test/new.png)\n")
        self.assertNotEqual(before[0]["target"], after[0]["target"])
        self.assertNotEqual(before[0]["content_sha256"], after[0]["content_sha256"])
        self.assertNotEqual(before[0]["finding_id"], after[0]["finding_id"])
        events = append_disposition([], before[0]["finding_id"], "addressed", "fixed")
        self.assertEqual(unresolved_delta(after, events), after)
        old_badge = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Finding\n")
        new_badge = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-medium-red) Finding\n")
        self.assertNotEqual(old_badge[0]["target"], new_badge[0]["target"])
        self.assertNotEqual(old_badge[0]["finding_id"], new_badge[0]["finding_id"])

    def test_same_line_badge_identity_stops_at_the_next_badge(self):
        prefix = b"![P1 Badge](https://img.shields.io/badge/P1-high-red) First "
        before = make_findings("run", HEAD, "codex_inline", "inline:1",
                               prefix + b"![P2 Badge](https://img.shields.io/badge/P2-high-red) Second\n")
        after = make_findings("run", HEAD, "codex_inline", "inline:1",
                              prefix + b"![P2 Badge](https://img.shields.io/badge/P2-high-red) Edited\n")
        self.assertEqual(before[0]["content_sha256"], after[0]["content_sha256"])
        self.assertNotEqual(before[1]["content_sha256"], after[1]["content_sha256"])
