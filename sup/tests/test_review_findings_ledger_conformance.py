import unittest
from sup.review_batch import findings as frozen
import sup.review_batch.ledger as ledger
from sup.review_batch.findings import parse_findings
from sup.review_batch.ledger import make_findings
HEAD = "a" * 40

class ReviewFindingsLedgerConformanceTests(unittest.TestCase):
    def test_inline_boundary_corpus_conforms_to_frozen_count_and_spans(self):
        badges = (
            "![P1 Badge](https://img.shields.io/badge/P1-high-red)",
            "![P2](https://img.shields.io/badge/P2-medium-yellow)",
        )
        units = ("P0 legacy zero", "P3 legacy three", badges[0], badges[1], "prose")
        corpus = list(units) + [a + "\n" + b for a in units for b in units]
        corpus += ["P1 First issue\nP2 Second issue", f"P1 First issue {badges[0]} second badge\nP2 Second issue",
                   f"{badges[0]} First issue\n\nprose continuation\n{badges[1]} Second issue"]
        for text in corpus:
            raw = text.encode()
            rows = ledger._inline_rows(raw)
            starts = []
            for line in text.splitlines(keepends=True):
                matches = list(ledger._INLINE_BADGE.finditer(line))
                if matches:
                    starts.extend(line[match.start():].rstrip("\n") for match in matches)
                elif ledger.inline_finding_boundaries(line):
                    starts.append(line.rstrip("\n"))
            self.assertEqual(len(rows), parse_findings(raw, "codex_inline"))
            self.assertEqual(len(rows), len(starts))
            self.assertTrue(all(row["content"].startswith(start) for row, start in zip(rows, starts)))
    def test_source_conformance_corpus_matches_validator_counts_or_refuses(self):
        badge = b"![P1 Badge](https://img.shields.io/badge/P1-high-red)"
        cloud_body = (b"Claude review CHANGES REQUESTED at head " + HEAD.encode() +
                      b"\nREVIEW-ATTEMPT: audit8-fixture-attempt\nREVIEW-INPUT: " + b"d" * 64 +
                      b"\n## Blocking findings\nsup/example.py:12 causes a concrete failure\n"
                      b"## Repair guidance\nRepair the concrete failure with a failing-first test.\n"
                      b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
                      b"## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\nImplement later\n")
        samples = [
            ("review_batch inputs: ordinary cloud", "cloud_review", b"ordinary text\n"),
            ("review_batch badge and heading", "codex_inline", badge + b"\n## P2: another issue"),
            (
                "review_batch structured cloud",
                "cloud_review",
                (
                    b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,'
                    b'"reason":"Concrete failure"}]\n'
                ),
            ),
            ("review_batch empty structured cloud", "cloud_review", b"REVIEW-FINDINGS: []\n"),
            ("audit8_b2_cloud comment fixture", "cloud_review", cloud_body),
            (
                "audit8_b2_cloud followup body",
                "cloud_review",
                (
                    b"## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\n"
                    b"Implement later\n"
                ),
            ),
            ("baloot source badge normalization input", "codex_inline", badge + b" Finding title\n"),
            ("review_batch inline count fixture", "codex_inline", b"P1 third\n"),
            ("prep producer no findings example", "luna", b"NO FINDINGS"),
            ("prep producer documented finding example", "luna", b"P1 | sup/a.py:4 | concrete defect | reproduce\n"),
            (
                "pre-review producer markdown fixture",
                "pre_review",
                (
                    b"VERDICT: BLOCK\n1. [P1] sup/example.py:12 breaks the guard "
                    b"and reproduces with fixture\nALL-FINDINGS-LISTED\n"
                ),
            ),
            ("cloud producer documented status", "cloud_review", b"Claude review PASS\n"),
            (
                "cloud producer documented structured finding",
                "cloud_review",
                (
                    b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
                    b'"reason":"concrete defect"}]\n'
                ),
            ),
            ("ledger zero inline result", "codex_inline", b"No findings.\n"),
            ("ledger badge then priority heading", "codex_inline", badge + b"\n## P2: another issue"),
            (
                "ledger continuation paragraph",
                "codex_inline",
                (
                    badge + b" Title and explanation\n\n"
                    b"Continuation paragraph with evidence.\n"
                ),
            ),
            (
                "ledger commonmark emphasis and link",
                "codex_inline",
                badge + b" **Bold *italic* [link](https://example.test)**\n",
            ),
            ("ledger badge inside bold", "codex_inline", b"**" + badge + b" Finding title**"),
            ("ledger nested list", "codex_inline", badge + b" Finding\n\n- Supporting list\n  - Nested detail\n"),
            ("ledger fenced content", "codex_inline", badge + b" Finding\n\n```py\nexample()\n```\n"),
            (
                "inline introductory prose",
                "codex_inline",
                b"Introductory prose before a finding.\n\n"
                + badge + b" Actual issue\n",
            ),
            ("inline trailing prose", "codex_inline", badge + b" Actual issue\n\nAdditional supporting prose.\n"),
            ("inline numbered boundary", "codex_inline", b"1. [P1] numbered issue\n"),
            ("inline finding boundary after intro", "codex_inline", b"Intro\n\nP2 the legacy issue\n"),
            (
                "inline two badges",
                "codex_inline",
                badge + b" One\n\n"
                b"![P2 Badge](https://img.shields.io/badge/P2-yellow) Two\n",
            ),
            (
                "inline badges in one paragraph",
                "codex_inline",
                badge + b" One "
                + b"![P2 Badge](https://img.shields.io/badge/P2-yellow) Two\n",
            ),
            ("cloud malformed response", "cloud_review", b"CHANGES REQUESTED\nREVIEW-FINDINGS: [{bad json}]\n"),
        ]
        disagreements = []
        for label, kind, raw in samples:
            with self.subTest(sample=label, kind=kind):
                try:
                    expected = parse_findings(raw, kind)
                except ValueError:
                    with self.assertRaises(ValueError):
                        make_findings("conformance", HEAD, kind, "source:conformance", raw)
                else:
                    try:
                        actual = len(make_findings("conformance", HEAD, kind, "source:conformance", raw))
                    except ValueError as error:
                        disagreements.append((label, expected, str(error)))
                        self.fail(f"validator counted {expected}, parser refused: {error}")
                    self.assertEqual(actual, expected)
        self.assertEqual(disagreements, [])
    def test_ledger_patterns_match_frozen_validator_patterns(self):
        self.assertIs(ledger._INLINE_BADGE, frozen._BADGE)
        legacy = next(value for value in frozen.parse_findings.__code__.co_consts
                      if isinstance(value, str) and value.startswith(r"^\s*"))
        self.assertEqual(ledger._INLINE_LEGACY_FINDING.pattern, legacy)

if __name__ == "__main__":
    unittest.main()
