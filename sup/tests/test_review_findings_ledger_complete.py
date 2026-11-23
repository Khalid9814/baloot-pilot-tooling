import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

from markdown_it import MarkdownIt

import sup.review_batch.ledger as ledger
from sup.review_batch.findings import parse_findings
from sup.review_batch.ledger import (
    append_disposition,
    build_index,
    finding_id,
    make_findings,
    parse_markdown,
    publish_ledger,
    source_receipt,
    unresolved_delta,
)


HEAD = "a" * 40
KINDS = ("pre_review", "luna", "cloud_review", "codex_inline")


def complete_receipts():
    empty_results = {"pre_review": b"VERDICT: APPROVE\n", "luna": b"NO FINDINGS\n",
                     "cloud_review": b"Claude review PASS\n", "codex_inline": b"No findings.\n"}
    return [source_receipt(kind, "source:" + kind, "complete", empty_results[kind], 0)
            for kind in KINDS]


class ReviewFindingsLedgerCompleteTests(unittest.TestCase):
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
            raw = text.encode(); rows = ledger._inline_rows(raw)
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
        cloud_body = (b"Claude review CHANGES REQUESTED at head " + HEAD.encode() + b"\n"
                      b"REVIEW-ATTEMPT: audit8-fixture-attempt\nREVIEW-INPUT: " + b"d" * 64 + b"\n"
                      b"## Blocking findings\nsup/example.py:12 causes a concrete failure\n"
                      b"## Repair guidance\nRepair the concrete failure with a failing-first test.\n"
                      b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
                      b"## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\nImplement later\n")
        samples = [
            ("review_batch inputs: ordinary cloud", "cloud_review", b"ordinary text\n"),
            ("review_batch badge and heading", "codex_inline", badge + b"\n## P2: another issue"),
            (
                "review_batch structured cloud",
                "cloud_review",
                b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,'
                b'"reason":"Concrete failure"}]\n',
            ),
            ("review_batch empty structured cloud", "cloud_review", b"REVIEW-FINDINGS: []\n"),
            ("audit8_b2_cloud comment fixture", "cloud_review", cloud_body),
            (
                "audit8_b2_cloud followup body",
                "cloud_review",
                b"## FOLLOWUP sample\nTHREAD-ID: PRRT_sample\n"
                b"Implement later\n",
            ),
            ("baloot source badge normalization input", "codex_inline", badge + b" Finding title\n"),
            ("review_batch inline count fixture", "codex_inline", b"P1 third\n"),
            ("prep producer no findings example", "luna", b"NO FINDINGS"),
            ("prep producer documented finding example", "luna", b"P1 | sup/a.py:4 | concrete defect | reproduce\n"),
            (
                "pre-review producer markdown fixture",
                "pre_review",
                b"VERDICT: BLOCK\n1. [P1] sup/example.py:12 breaks the guard "
                b"and reproduces with fixture\nALL-FINDINGS-LISTED\n",
            ),
            ("cloud producer documented status", "cloud_review", b"Claude review PASS\n"),
            (
                "cloud producer documented structured finding",
                "cloud_review",
                b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
                b'"reason":"concrete defect"}]\n',
            ),
            ("ledger zero inline result", "codex_inline", b"No findings.\n"),
            ("ledger badge then priority heading", "codex_inline", badge + b"\n## P2: another issue"),
            (
                "ledger continuation paragraph",
                "codex_inline",
                badge + b" Title and explanation\n\n"
                b"Continuation paragraph with evidence.\n",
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

    def test_identity_binds_run_head_source_target_and_content(self):
        base = ("run-1", HEAD, "luna", "review:1", "sup/a.py:4", "body")
        expected = finding_id(*base)
        for index in range(len(base)):
            changed = list(base)
            changed[index] = "b" * 40 if index == 1 else str(changed[index]) + "-changed"
            self.assertNotEqual(expected, finding_id(*changed))
        sample = b"P1 | sup/a.py:4 | concrete defect | reproduce with fixture\n"
        rows = make_findings("run-1", HEAD, "luna", "review:1", sample)
        self.assertEqual(rows[0]["location"], "sup/a.py:4")
        with self.assertRaisesRegex(ValueError, "duplicate finding identity"):
            make_findings("r", HEAD, "luna", "s", sample + sample)

    def test_luna_four_fields_each_bind_identity_and_content_hash(self):
        base = "P1 | sup/a.py:4 | defect | reproduction"
        first = make_findings("run", HEAD, "luna", "review:1", base)
        for changed in (base.replace("P1", "P2"), base.replace("sup/a.py:4", "sup/b.py:5"),
                        base.replace("defect", "other defect"),
                        base.replace("reproduction", "other reproduction")):
            rows = make_findings("run", HEAD, "luna", "review:1", changed)
            self.assertNotEqual(rows[0]["finding_id"], first[0]["finding_id"])
            self.assertNotEqual(rows[0]["content_sha256"], first[0]["content_sha256"])

    def test_luna_grammar_rejects_partial_and_pipe_injection(self):
        valid = b"P1 | sup/a.py:4 | concrete defect | reproduce\n"
        for raw in (valid + b"Coverage unavailable\n",
                    b"P1 | sup/a.py | defect | reproduce\n",
                    b"P1 | sup/a.py:4 | defect | reproduce | extra\n",
                    b"NO FINDINGS\n" + valid):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "malformed Luna"):
                make_findings("run", HEAD, "luna", "review:1", raw)

    def test_empty_or_whitespace_source_is_incomplete_for_every_kind(self):
        messages = {"pre_review": "empty pre-review findings", "luna": "empty Luna findings",
                    "cloud_review": "empty cloud findings", "codex_inline": "empty inline findings"}
        for kind in KINDS:
            for raw in (b"", b" \t\r\n "):
                with self.subTest(kind=kind, raw=raw):
                    with self.assertRaisesRegex(ValueError, "^" + messages[kind] + "$"):
                        make_findings("run", HEAD, kind, "source:1", raw)
                    with self.assertRaisesRegex(ValueError, "^" + messages[kind] + "$"):
                        source_receipt(kind, "source:1", "complete", raw, 0)
        with self.assertRaisesRegex(ValueError, "^malformed Luna findings$"):
            make_findings("run", HEAD, "luna", "source:1", b"no issue\n")

    def test_markdown_tokens_preserve_multiline_finding_targets(self):
        raw = (b"- Finding targets [sup/a.py](https://example.test/a)\n"
               b"  and continues with detail\n"
               b"\n  ```text\n  - not a finding\n  ```\n"
               b"- Second target\n")
        self.assertEqual(parse_markdown(raw), [
            {"target": "Finding targets [sup/a.py](https://example.test/a) and continues with detail "
                      "```text\n- not a finding\n```"},
            {"target": "Second target"},
        ])

    def test_pre_review_producer_markdown_and_unvalidated_bullet_refuse(self):
        raw = (b"VERDICT: BLOCK\n"
               b"1. [P1] sup/example.py:12 breaks the guard and reproduces with fixture\n"
               b"ALL-FINDINGS-LISTED\n")
        rows = make_findings("run", HEAD, "pre_review", "review:1", raw)
        self.assertEqual(len(rows), 1)
        self.assertIn("sup/example.py:12", rows[0]["target"])
        with self.assertRaisesRegex(ValueError, "pre-review findings structure mismatch"):
            make_findings("run", HEAD, "pre_review", "review:1", raw + b"- unclassified note\n")

    def test_cloud_and_inline_formats_create_reconcilable_findings(self):
        cloud = b'REVIEW-FINDINGS: [{"path":"sup/example.py","line":12,"reason":"Concrete failure"}]\n'
        inline = b'![P1 Badge](https://img.shields.io/badge/P1-high-red)\n## P2: another issue'
        findings = make_findings("run", HEAD, "cloud_review", "review-comment:1", cloud)
        findings.extend(make_findings("run", HEAD, "codex_inline", "inline-comment:2", inline))
        targets = ["P1 Badge (https://img.shields.io/badge/P1-high-red)", "P2: another issue"]
        self.assertEqual([row["target"] for row in findings[1:]], targets)
        self.assertEqual(findings[0]["description"], "sup/example.py:12 Concrete failure")
        self.assertEqual(findings[0]["target"], "file")
        expected_ids = [
            "acce37a9b91830b74ed1cf6398296b8e29ce3546955d85f9759ff1342aa97cea",
            "325250167a5e30d12235521eacd6d5a99c5925435174dbfa9725f39f605117ad",
            "548dfa7ddf55cdf1a8eb2968070631b4a97c8c9dbdc57405332e46944941506d",
        ]
        self.assertEqual([row["finding_id"] for row in findings], expected_ids)
        receipts = complete_receipts()
        receipts[2] = source_receipt("cloud_review", "review-comment:1", "complete", cloud, 1)
        receipts[3] = source_receipt("codex_inline", "inline-comment:2", "complete", inline, 2)
        index = build_index("run", HEAD, findings, receipts)
        self.assertEqual(index["total_findings"], 3)

    def test_inline_title_edit_changes_identity_and_reopens_finding(self):
        first = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) First title\n")
        changed = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Edited title\n")
        self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
        self.assertNotEqual(first[0]["finding_id"], changed[0]["finding_id"])
        events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
        self.assertEqual(unresolved_delta(changed, events), changed)

    def test_fence_content_changes_markdown_identity_and_reopens_finding(self):
        for kind in ("pre_review",):
            first = make_findings("run", HEAD, kind, "review:1",
                                  b"1. [P1] Same prose\n\n   ```py\n   old()\n   ```\n")
            changed = make_findings("run", HEAD, kind, "review:1",
                                    b"1. [P1] Same prose\n\n   ```py\n   new()\n   ```\n")
            info_changed = make_findings("run", HEAD, kind, "review:1",
                                         b"1. [P1] Same prose\n\n   ```text\n   old()\n   ```\n")
            with self.subTest(kind=kind):
                self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
                self.assertNotEqual(first[0]["content_sha256"], info_changed[0]["content_sha256"])
                events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
                self.assertEqual(unresolved_delta(changed, events), changed)

    def test_reference_definition_titles_bind_markdown_identity(self):
        cases = (
            ("pre_review", b'1. [P1] Same prose see [x][r]\n\n[r]: https://a.test "old"\n',
             b'1. [P1] Same prose see [x][r]\n\n[r]: https://a.test "new"\n'),
            ("pre_review", b'1. [P1] Same prose see ![x][r]\n\n[r]: https://a.test "old"\n',
             b'1. [P1] Same prose see ![x][r]\n\n[r]: https://a.test "new"\n'),
            ("codex_inline", b'![P1 Badge](https://img.shields.io/badge/P1-high-red) Same ![x][r]\n'
             b'![P2 Badge](https://img.shields.io/badge/P2-high-red) Other\n\n[r]: https://a.test "old"\n',
             b'![P1 Badge](https://img.shields.io/badge/P1-high-red) Same ![x][r]\n'
             b'![P2 Badge](https://img.shields.io/badge/P2-high-red) Other\n\n[r]: https://a.test "new"\n'),
        )
        for kind, before_raw, after_raw in cases:
            before = make_findings("run", HEAD, kind, "review:1", before_raw)
            after = make_findings("run", HEAD, kind, "review:1", after_raw)
            with self.subTest(kind=kind):
                self.assertNotEqual(before[0]["content_sha256"], after[0]["content_sha256"])
                self.assertNotEqual(before[0]["finding_id"], after[0]["finding_id"])

    def test_markdown_text_token_types_bind_identity_and_reopen(self):
        cases = (
            ("paragraph inline children", b"  detail old\n", b"  detail new\n"),
            ("fence", b"\n   ```py\n   old()\n   ```\n", b"\n   ```py\n   new()\n   ```\n"),
            ("code_block", b"\n      old()\n", b"\n      new()\n"),
            ("html_block", b"\n   <div>old</div>\n", b"\n   <div>new</div>\n"),
            ("html_inline", b"  <span>old</span>\n", b"  <span>new</span>\n"),
            ("code_inline", b"  `old()`\n", b"  `new()`\n"),
            ("heading content", b"\n   ## old\n", b"\n   ## new\n"),
            ("blockquote content", b"\n   > old\n", b"\n   > new\n"),
            ("table cell text (table syntax)", b"\n   | old |\n   | --- |\n", b"\n   | new |\n   | --- |\n"),
            ("softbreak", b"  first\n  old\n", b"  first\n  new\n"),
            ("hardbreak", b"  first  \n  old\n", b"  first  \n  new\n"),
        )
        for token_type, before, after in cases:
            raw_before = b"1. [P1] Same prose\n" + before
            raw_after = b"1. [P1] Same prose\n" + after
            with self.subTest(token_type=token_type):
                parser = MarkdownIt("commonmark").enable("table")
                parser_context = (patch("sup.review_batch.ledger.MarkdownIt", return_value=parser)
                                  if token_type.startswith("table cell") else nullcontext())
                with parser_context:
                    first = make_findings("run", HEAD, "pre_review", "review:1", raw_before)
                    changed = make_findings("run", HEAD, "pre_review", "review:1", raw_after)
                self.assertEqual(len(first), 1)
                self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
                self.assertNotEqual(first[0]["finding_id"], changed[0]["finding_id"])
                events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
                self.assertEqual(unresolved_delta(changed, events), changed)

    def test_fence_in_list_item_stays_in_parent_finding(self):
        rows = make_findings("run", HEAD, "pre_review", "review:1",
                             b"1. [P1] Parent prose\n\n   ```text\n   - Not a finding\n   ```\n")
        self.assertEqual(len(rows), 1)
        self.assertIn("text", rows[0]["target"])
        self.assertIn("- Not a finding", rows[0]["target"])

    def test_inline_and_cloud_code_content_changes_hashes(self):
        badge = b"![P2 Badge](https://img.shields.io/badge/P2-yellow) Same prose"
        first_inline = make_findings("run", HEAD, "codex_inline", "inline:1",
                                     badge + b" `old()`\n\n```py\nold()\n```\n")
        changed_inline = make_findings("run", HEAD, "codex_inline", "inline:1",
                                        badge + b" `new()`\n\n```py\nnew()\n```\n")
        self.assertNotEqual(first_inline[0]["content_sha256"], changed_inline[0]["content_sha256"])
        cloud = lambda code: (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":1,'
                              b'"reason":"Same prose ' + code + b'"}]\n')
        first_cloud = make_findings("run", HEAD, "cloud_review", "cloud:1", cloud(b"`old()`"))
        changed_cloud = make_findings("run", HEAD, "cloud_review", "cloud:1", cloud(b"`new()`"))
        self.assertNotEqual(first_cloud[0]["content_sha256"], changed_cloud[0]["content_sha256"])

    def test_each_source_path_binds_supported_markdown_content_and_reopens(self):
        cases = (
            ("inline children", "detail old", "detail new"),
            ("fence", "```py\nold()\n```", "```py\nnew()\n```"),
            ("code_block", "    old()", "    new()"),
            ("html_block", "<div>old</div>", "<div>new</div>"),
            ("html_inline", "<span>old</span>", "<span>new</span>"),
            ("code_inline", "`old()`", "`new()`"),
            ("heading", "## old", "## new"),
            ("blockquote", "> old", "> new"),
            ("table cell", "| old |\n| --- |", "| new |\n| --- |"),
            ("softbreak", "first\nold", "first\nnew"),
            ("hardbreak", "first  \nold", "first  \nnew"),
        )
        badge = "![P1 Badge](https://img.shields.io/badge/P1-high-red) Same prose"
        list_body = lambda body: "   " + body.replace("\n", "\n   ")
        for token_type, before, after in cases:
            builders = {
                "pre_review": lambda body: f"1. [P1] Same prose\n\n{list_body(body)}\n",
                "cloud_review": lambda body: f"1. [P1] Same prose\n\n{list_body(body)}\n",
                "codex_inline": lambda body: f"{badge}\n\n{body}\n",
            }
            for kind, build in builders.items():
                with self.subTest(kind=kind, token_type=token_type):
                    parser_context = (patch("sup.review_batch.ledger.MarkdownIt",
                                            return_value=MarkdownIt("commonmark").enable("table"))
                                      if token_type == "table cell" else nullcontext())
                    with parser_context:
                        first = make_findings("run", HEAD, kind, "source:1",
                                              build(before).encode())
                        changed = make_findings("run", HEAD, kind, "source:1",
                                                build(after).encode())
                    self.assertEqual(len(first), 1)
                    self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
                    self.assertNotEqual(first[0]["finding_id"], changed[0]["finding_id"])
                    events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
                    self.assertEqual(unresolved_delta(changed, events), changed)

        luna_fields = (
            ("severity", "P1", "P2"),
            ("location", "sup/a.py:4", "sup/b.py:5"),
            ("defect", "same defect", "changed defect"),
            ("reproduction", "same reproduction", "changed reproduction"),
        )
        for field, before, after in luna_fields:
            record = {"severity": "P1", "location": "sup/a.py:4",
                      "defect": "same defect", "reproduction": "same reproduction"}
            first_record = dict(record, **{field: before})
            changed_record = dict(record, **{field: after})
            render = lambda row: " | ".join(row[key] for key in
                                            ("severity", "location", "defect", "reproduction"))
            with self.subTest(kind="luna", field=field):
                first = make_findings("run", HEAD, "luna", "source:1", render(first_record))
                changed = make_findings("run", HEAD, "luna", "source:1", render(changed_record))
                self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
                self.assertNotEqual(first[0]["finding_id"], changed[0]["finding_id"])
                events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
                self.assertEqual(unresolved_delta(changed, events), changed)
        luna_markdown = (
            ("inline text", "plain old", "plain new"),
            ("html_block", "<div>old</div>", "<div>new</div>"),
            ("html_inline", "<span>old</span>", "<span>new</span>"),
            ("code_inline", "`old()`", "`new()`"),
            ("image", "![old](https://example.test/old)", "![new](https://example.test/new)"),
        )
        for token_type, before, after in luna_markdown:
            render = lambda defect: f"P1 | sup/a.py:4 | {defect} | reproduce"
            with self.subTest(kind="luna", token_type=token_type):
                first = make_findings("run", HEAD, "luna", "source:1", render(before))
                changed = make_findings("run", HEAD, "luna", "source:1", render(after))
                self.assertNotEqual(first[0]["content_sha256"], changed[0]["content_sha256"])
                self.assertNotEqual(first[0]["finding_id"], changed[0]["finding_id"])
                events = append_disposition([], first[0]["finding_id"], "addressed", "fixed")
                self.assertEqual(unresolved_delta(changed, events), changed)

    def test_cloud_target_side_changes_identity_and_reopens_disposition(self):
        head = (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
                b'"reason":"Same issue"}]\n')
        base = (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
                b'"target":"base-file","base":"' + HEAD.encode() +
                b'","reason":"Same issue"}]\n')
        head_rows = make_findings("run", HEAD, "cloud_review", "review-comment:1", head)
        base_rows = make_findings("run", HEAD, "cloud_review", "review-comment:1", base)
        self.assertEqual(head_rows[0]["target"], "file")
        self.assertEqual(base_rows[0]["target"], "base-file")
        self.assertEqual(base_rows[0]["base"], HEAD)
        self.assertNotEqual(head_rows[0]["finding_id"], base_rows[0]["finding_id"])
        self.assertNotEqual(head_rows[0]["content_sha256"], base_rows[0]["content_sha256"])
        changed_base = base.replace(HEAD.encode(), b"b" * 40)
        changed_base_rows = make_findings(
            "run", HEAD, "cloud_review", "review-comment:1", changed_base)
        self.assertNotEqual(base_rows[0]["finding_id"], changed_base_rows[0]["finding_id"])
        self.assertNotEqual(base_rows[0]["content_sha256"], changed_base_rows[0]["content_sha256"])
        events = append_disposition([], head_rows[0]["finding_id"], "addressed", "fixed")
        self.assertEqual(unresolved_delta(base_rows, events), base_rows)

    def test_cloud_head_and_base_findings_do_not_collapse(self):
        raw = (b'REVIEW-FINDINGS: [{"path":"sup/a.py","line":4,'
               b'"reason":"Same issue"},{"path":"sup/a.py","line":4,'
               b'"target":"base-file","base":"' + HEAD.encode() +
               b'","reason":"Same issue"}]\n')
        rows = make_findings("run", HEAD, "cloud_review", "review-comment:1", raw)
        self.assertEqual(len({row["finding_id"] for row in rows}), 2)

    def test_inline_finding_retains_continuation_paragraph_in_row(self):
        rows = make_findings(
            "run", HEAD, "codex_inline", "inline-comment:1",
            b"![P2 Badge](https://img.shields.io/badge/P2-yellow) Title and explanation\n"
            b"\nContinuation paragraph with additional evidence.\n")
        self.assertEqual(rows[0]["target"],
                         "P2 Badge (https://img.shields.io/badge/P2-yellow) Title and explanation\n\n"
                         "Continuation paragraph with additional evidence.")

    def test_inline_commonmark_corpus_token_types_always_render_as_strings(self):
        corpus = (
            "![P2 Badge](https://img.shields.io/badge/P2-yellow) **Bold *italic* "
            "[link label](https://example.test/review) ![image alt]"
            "(https://example.test/image.png) ~~strikethrough~~**\n\n"
            "### Supporting heading\n\n- list item\n\n"
            "```py\nexample()\n```\n\n    indented code\n\n"
            "Inline <span>HTML</span>.\n\n<div>Block HTML</div>\n")
        tokens = MarkdownIt("commonmark").parse(corpus)
        rendered_tokens = [token for token in tokens]
        rendered_tokens.extend(child for token in tokens for child in token.children or ())
        self.assertTrue(rendered_tokens)
        token_types = {token.type for token in rendered_tokens}
        self.assertIn("strong_open", token_types)
        self.assertIn("link_open", token_types)
        self.assertIn("image", token_types)
        for token in rendered_tokens:
            with self.subTest(token_type=token.type):
                self.assertIsInstance(ledger._markdown_token_text(token), str)

        rows = make_findings("run", HEAD, "codex_inline", "inline:corpus", corpus)
        self.assertEqual(len(rows), 1)
        self.assertIn("https://example.test/review", rows[0]["target"])
        self.assertIn("image alt", rows[0]["target"])

    def test_inline_bold_badge_and_link_render_exact_targets(self):
        badge = make_findings(
            "run", HEAD, "codex_inline", "inline:bold-badge",
            b"**![P2 Badge](https://img.shields.io/badge/P2-yellow) Finding title**")
        self.assertEqual(badge[0]["target"],
                         "P2 Badge (https://img.shields.io/badge/P2-yellow) Finding title")
        linked = make_findings(
            "run", HEAD, "codex_inline", "inline:link",
            b"![P1 Badge](https://img.shields.io/badge/P1-high-red) Read "
            b"[the review guide](https://example.test/review) now")
        self.assertEqual(linked[0]["target"],
                         "P1 Badge (https://img.shields.io/badge/P1-high-red) Read the review "
                         "guide (https://example.test/review) now")

    def test_inline_indented_legacy_finding_rejects_missing_inline_token(self):
        with self.assertRaisesRegex(ValueError, "^inline findings structure mismatch$"):
            make_findings("run", HEAD, "codex_inline", "inline-comment:1", b"    P1 foo")

    def test_cloud_legacy_text_and_stray_bullet_mismatch_finding_count(self):
        for raw in (b"P1 thing", b"APPROVED\n- note"):
            with self.subTest(raw=raw), self.assertRaisesRegex(
                    ValueError, "^cloud findings structure mismatch$"):
                make_findings("run", HEAD, "cloud_review", "review-comment:1", raw)

    def test_nested_list_preserves_parent_finding_target(self):
        rows = parse_markdown(b"- Parent finding\n  - Supporting detail\n")
        self.assertIn({"target": "Parent finding"}, rows)

    def test_pre_review_sublist_is_supporting_content_at_each_depth(self):
        cases = (
            ("depth 2 bullet", b"   - Supporting detail", b"   - Revised detail"),
            ("depth 2 numbered", b"   1. Supporting detail", b"   1. Revised detail"),
            ("depth 3 bullet", b"   - Level two\n      - Supporting detail",
             b"   - Level two\n      - Revised detail"),
            ("depth 3 numbered", b"   1. Level two\n      1. Supporting detail",
             b"   1. Level two\n      1. Revised detail"),
        )
        for label, before_detail, after_detail in cases:
            before = b"1. [P1] Parent defect\n" + before_detail + b"\n"
            after = b"1. [P1] Parent defect\n" + after_detail + b"\n"
            with self.subTest(depth=label):
                first = make_findings("run", HEAD, "pre_review", "review:1", before)
                changed = make_findings("run", HEAD, "pre_review", "review:1", after)
                self.assertEqual(len(first), 1)
                self.assertIn("Supporting detail", first[0]["target"])
                self.assertEqual(len(changed), 1)
                self.assertNotEqual(first[0]["content_sha256"],
                                    changed[0]["content_sha256"])

    def test_large_source_is_fully_addressable_across_pages(self):
        raw = "\n".join(f"P1 | sup/file{index}.py:1 | defect {index} | reproduce {index}"
                         for index in range(137)).encode()
        findings = make_findings("run", HEAD, "luna", "review:1", raw)
        receipts = complete_receipts()
        receipts[1] = source_receipt("luna", "review:1", "complete", raw, len(findings))
        index = build_index("run", HEAD, findings, receipts, page_size=17)
        self.assertEqual(index["total_findings"], 137)
        self.assertEqual(index["page_count"], 9)
        self.assertEqual(sum(page["count"] for page in index["pages"]), 137)
        self.assertEqual(len({row["finding_id"] for page in index["pages"] for row in page["findings"]}), 137)
        self.assertEqual([page["page"] for page in index["pages"]], list(range(1, 10)))
        self.assertTrue(all(page["reference"] and page["source_sha256"] for page in index["pages"]))
        with self.assertRaisesRegex(ValueError, "review findings source pending"):
            build_index("run", HEAD, findings, receipts, page_size=17, pages=[])

    def test_dispositions_append_and_next_delta_reopens_only_unresolved(self):
        rows = make_findings("run", HEAD, "luna", "review:1",
                             b"P1 | sup/a.py:1 | one | reproduce\n"
                             b"P2 | sup/b.py:2 | two | reproduce\n"
                             b"P0 | sup/c.py:3 | three | reproduce\n")
        events = append_disposition([], rows[0]["finding_id"], "addressed", "fix-1")
        prior = json.dumps(events, sort_keys=True)
        events = append_disposition(events, rows[1]["finding_id"], "deferred", "later")
        events = append_disposition(events, rows[2]["finding_id"], "contradicted", "evidence")
        self.assertEqual(json.dumps(events[:1], sort_keys=True), prior)
        self.assertEqual(unresolved_delta(rows, events), [])
        self.assertEqual([row["finding_id"] for row in unresolved_delta(rows, [])],
                         [row["finding_id"] for row in rows])

    def test_each_incomplete_source_blocks_complete_index(self):
        rows = make_findings("run", HEAD, "luna", "review:1",
                             b"P1 | sup/a.py:1 | target | reproduce\n")
        states = ("pending", "malformed", "truncated", "unavailable")
        for state in states:
            with self.subTest(state=state):
                receipts = complete_receipts()
                receipts[0] = source_receipt("pre_review", "source:pre_review", state, None, 0)
                with self.assertRaisesRegex(ValueError, "review findings source pending"):
                    build_index("run", HEAD, rows, receipts)
        receipts = complete_receipts()[:-1]
        with self.assertRaisesRegex(ValueError, "review findings source pending"):
            build_index("run", HEAD, rows, receipts)
        with self.assertRaisesRegex(ValueError, "review findings source pending"):
            build_index("run", HEAD, rows, complete_receipts() + [
                source_receipt("codex_inline", "inline:failed", "unavailable", None, 0)])

    def test_receipt_finding_counts_must_match_indexed_findings(self):
        receipts = complete_receipts()
        receipts[0]["finding_count"] = 1
        with self.assertRaisesRegex(ValueError, "^review findings count mismatch$"):
            build_index("run", HEAD, [], receipts)

    def test_luna_count_only_receipt_mismatch_refuses_complete_index(self):
        findings = make_findings("run", HEAD, "luna", "review:1",
                                 b"P1 | sup/a.py:1 | issue | reproduce\n")
        receipts = complete_receipts()
        receipts[1].update(source_id="review:1", finding_count=0)
        with self.assertRaisesRegex(ValueError, "^review findings count mismatch$"):
            build_index("run", HEAD, findings, receipts)

    def test_index_rows_must_match_receipt_source_content(self):
        raw = b"1. [P1] sup/a.py:4 concrete defect\n"
        findings = make_findings("run", HEAD, "pre_review", "source:pre_review", raw)
        receipts = [source_receipt("pre_review", "source:pre_review", "complete", raw, 1),
                    *complete_receipts()[1:]]
        forged = dict(findings[0], target="sup/b.py:8 different defect")
        forged["content_sha256"] = ledger._sha(forged["target"].encode())
        forged["finding_id"] = finding_id(
            "run", HEAD, "pre_review", "source:pre_review", forged["target"], forged["target"])
        with self.assertRaisesRegex(ValueError, "review findings content mismatch"):
            build_index("run", HEAD, [forged], receipts)

    def test_publish_is_create_once_and_rejects_different_collision(self):
        ledger = build_index("run", HEAD, [], complete_receipts())
        with tempfile.TemporaryDirectory() as directory:
            first = publish_ledger(directory, "ledger.json", ledger)
            self.assertEqual(publish_ledger(directory, "ledger.json", ledger), first)
            with self.assertRaisesRegex(ValueError, "ledger collision differs"):
                publish_ledger(directory, "ledger.json", {**ledger, "run_id": "other"})
            self.assertEqual(json.loads(first.read_text())["run_id"], "run")


if __name__ == "__main__":
    unittest.main()
