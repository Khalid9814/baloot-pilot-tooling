"""Self packet identity must be exact without weakening foreign ownership."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.test_overlapcheck import FILE, checker, comment, observe, packet, pull

TASK = "plan-packet-X"
PACKET_ID = 6579758333
URL = "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-"


class SelfPacketTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        for attribute, name in (
            ("RETIREMENTS_PATH", "retired.json"),
            ("RELEASES_PATH", "released.json"),
            ("CLAIM_PATHS_PATH", "claimed.json"),
        ):
            path = self.root / name
            path.write_text("{}\n", encoding="utf-8")
            replacement = patch.object(checker, attribute, path)
            replacement.start()
            self.addCleanup(replacement.stop)
        replacement = patch.object(checker, "TASK_RESULTS_DIR", self.root, create=True)
        replacement.start()
        self.addCleanup(replacement.stop)

    def write_result(self, task=TASK, first_line=None):
        if first_line is None:
            first_line = "NEEDS-CLAUDE: " + URL + str(PACKET_ID)
        (self.root / (task + "-result.md")).write_text(first_line + "\nPacket evidence.\n", encoding="utf-8")

    def own_packet(self, declaration=None):
        # The observed c6579758333 failure shape: no STATUS/admission or self task
        # identifier in the body. Only the analysis result identifies its comment.
        if declaration is None:
            declaration = f"`{FILE}`"
        return comment("# Verifier continuation packet\n\nEXPECTED_FILES: " + declaration, PACKET_ID)

    def assert_self(self, output, identifier=PACKET_ID):
        self.assertIn("SELF packet comment " + str(identifier), output)
        self.assertNotIn("CONFLICT", output)

    def test_result_first_line_identifies_headerless_and_malformed_self_packets(self):
        self.write_result()
        for declaration in (f"`{FILE}`", "bounded verifier edits after approval"):
            with self.subTest(declaration=declaration):
                own = self.own_packet(declaration)
                self.assertEqual(checker.claim_kind(own["body"])[0], "UNCLASSIFIED")
                code, output, _, _ = observe([own], flags=["--self-task", TASK])
                self.assertEqual(code, 0, output)
                self.assert_self(output)

    def test_same_packet_without_its_self_task_still_conflicts(self):
        self.write_result()
        for flags in ([], ["--self-task", "impl-other-task"]):
            with self.subTest(flags=flags):
                code, output, _, _ = observe([self.own_packet()], flags=flags)
                self.assertEqual(code, 3, output)
                self.assertIn("UNCLASSIFIED", output)
                self.assertNotIn("SELF", output)

    def test_foreign_unclassified_and_unparseable_packets_still_conflict(self):
        self.write_result()
        for declaration in (f"`{FILE}`", "ask the supervisor"):
            with self.subTest(declaration=declaration):
                foreign = {**self.own_packet(declaration), "id": PACKET_ID + 1}
                code, output, _, _ = observe([foreign], flags=["--self-task", TASK])
                self.assertEqual(code, 3, output)
                self.assertIn("packet comment " + str(PACKET_ID + 1), output)
                self.assertNotIn("SELF", output)

    def test_exact_body_named_analysis_task_is_self(self):
        for declaration in (
            "Task: " + TASK,
            "Analysis task: " + TASK + ". Recommendation: wait.",
            "**Task:** `" + TASK + "`",
            "TASK_CODE: " + TASK,
        ):
            with self.subTest(declaration=declaration):
                own = comment(declaration + "\nEXPECTED_FILES: unsupported scope", PACKET_ID)
                code, output, _, _ = observe([own], flags=["--self-task", TASK])
                self.assertEqual(code, 0, output)
                self.assert_self(output)

    def test_different_task_containing_self_id_as_substring_is_foreign(self):
        for other in (TASK + "-more", "other-" + TASK, TASK + "_more", TASK + "1"):
            with self.subTest(other=other):
                foreign = packet(task=other)
                foreign["body"] = foreign["body"].replace("TASK_CODE:", "Analysis task:")
                code, output, _, _ = observe([foreign], flags=["--self-task", TASK])
                self.assertEqual(code, 3, output)
                self.assertNotIn("SELF", output)

    def test_dependency_mentions_do_not_make_foreign_packet_self(self):
        foreign = packet(task="FOREIGN-1", extra="Depends on " + TASK + ".")
        code, output, _, _ = observe([foreign], flags=["--self-task", TASK])
        self.assertEqual(code, 3, output)
        self.assertNotIn("SELF", output)

    def test_numbered_task_heading_match_must_be_exact(self):
        for task, expected in (("IMPL-1", 0), ("IMPL-1-more", 3), ("IMPL-1_MORE", 3)):
            with self.subTest(task=task):
                body = f"1) {task} scope request: APPROVED, bounded. EXPECTED_FILES: `{FILE}`"
                code, output, _, _ = observe([comment(body)], flags=["--self-task", "IMPL-1"])
                self.assertEqual(code, expected, output)
                self.assertIn("SELF" if expected == 0 else "CONFLICT", output)

    def test_quoted_or_fenced_task_declarations_are_not_ownership(self):
        for label in ("Task", "Analysis task", "TASK_CODE"):
            for example in (f"\n\n```text\n{label}: {TASK}\n```", f"\n\n> {label}: {TASK}"):
                with self.subTest(example=example):
                    foreign = packet(task="FOREIGN-1", extra=example)
                    code, output, _, _ = observe([foreign], flags=["--self-task", TASK])
                    self.assertEqual(code, 3, output)
                    self.assertNotIn("SELF", output)

    def test_only_first_result_line_can_identify_self(self):
        self.write_result(first_line="STATE: DONE\nNEEDS-CLAUDE: " + URL + str(PACKET_ID))
        code, output, _, _ = observe([self.own_packet()], flags=["--self-task", TASK])
        self.assertEqual(code, 3, output)
        self.assertNotIn("SELF", output)

    def test_unrelated_or_inexact_result_links_do_not_exempt_comment(self):
        links = (
            URL.replace("Khalid9814/baloot-platform", "other/project") + str(PACKET_ID),
            URL.replace("/1527#", "/1528#") + str(PACKET_ID),
            URL + str(PACKET_ID) + "0",
            URL + str(PACKET_ID) + "-extra",
            "https://example.com/#issuecomment-" + str(PACKET_ID),
        )
        for link in links:
            with self.subTest(link=link):
                self.write_result(first_line="NEEDS-CLAUDE: " + link)
                code, output, _, _ = observe([self.own_packet()], flags=["--self-task", TASK])
                self.assertEqual(code, 3, output)
                self.assertNotIn("SELF", output)

    def test_missing_result_keeps_foreign_comment_conflicting(self):
        code, output, _, _ = observe([self.own_packet()], flags=["--self-task", TASK])
        self.assertEqual(code, 3, output)
        self.assertNotIn("SELF", output)

    def test_result_lookup_honors_any_repeated_self_task(self):
        self.write_result()
        code, output, _, _ = observe(
            [self.own_packet()], flags=["--self-task", "impl-other-task", "--self-task", TASK],
        )
        self.assertEqual(code, 0, output)
        self.assert_self(output)

    def test_self_packet_never_exempts_open_pr_files(self):
        self.write_result()
        code, output, _, _ = observe(
            [self.own_packet()], prs=[pull()], files={12: [{"filename": FILE}]},
            flags=["--self-task", TASK],
        )
        self.assertEqual(code, 3, output)
        self.assertIn("SELF packet comment " + str(PACKET_ID), output)
        self.assertIn("CONFLICT " + FILE + "  <-  open PR #12", output)

    def test_self_packet_never_exempts_another_packet_on_same_path(self):
        self.write_result()
        foreign = packet(task="FOREIGN-1")
        code, output, _, _ = observe([self.own_packet(), foreign], flags=["--self-task", TASK])
        self.assertEqual(code, 3, output)
        self.assertIn("SELF packet comment " + str(PACKET_ID), output)
        self.assertIn("CONFLICT " + FILE + "  <-  packet comment " + str(foreign["id"]), output)

    def test_archive_result_link_identifies_archive_self_comment(self):
        self.write_result(first_line="NEEDS-CLAUDE: " + URL.replace("/1527#", "/929#") + str(PACKET_ID))
        code, output, _, _ = observe(archive=[self.own_packet()], flags=["--self-task", TASK])
        self.assertEqual(code, 0, output)
        self.assert_self(output)

    def test_self_identity_precedes_per_comment_retirement_checks(self):
        self.write_result()
        entry = {"task": TASK, "retired_at": "2026-11-01T13:30:00Z"}
        with patch.object(checker, "load_retirements", return_value={str(PACKET_ID): entry}), \
                patch.object(checker, "retirement_notice", side_effect=AssertionError("self entered retirement checks")):
            code, output, _, _ = observe([self.own_packet()], flags=["--self-task", TASK])
        self.assertEqual(code, 0, output)
        self.assert_self(output)
