import unittest

from sup.review_batch.ledger import (
    append_disposition,
    make_findings,
    source_receipt,
    unresolved_delta,
)


HEAD = "a" * 40


class ReviewFindingsLedgerReceiptTests(unittest.TestCase):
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
