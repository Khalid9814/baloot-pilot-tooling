import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from packet import build_packet, classify_hit, physical_line_count
from packet import gh_api, open_pr_file_lists


class PacketTests(unittest.TestCase):
    def test_physical_line_count_handles_empty_trailing_and_cr_lines(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sample.txt"
            path.write_bytes(b"")
            self.assertEqual(physical_line_count(path), 0)
            path.write_bytes(b"one\ntwo\n")
            self.assertEqual(physical_line_count(path), 2)
            path.write_bytes(b"one\rtwo\r")
            self.assertEqual(physical_line_count(path), 2)

    def test_reference_hits_are_labeled_as_candidates(self):
        self.assertEqual(classify_hit("apps/api/src/example.spec.ts", "path"), "tests")
        self.assertEqual(classify_hit("scripts/verify-example.mjs", "path"), "verifiers")
        self.assertEqual(classify_hit("apps/api/src/module.json", "path"), "pinned lists / registries")

    def test_missing_gh_and_malformed_rest_responses_are_unknown(self):
        with patch("packet.subprocess.run", side_effect=FileNotFoundError("gh unavailable")):
            result = gh_api("repos/example/repo/pulls?state=open")
            self.assertEqual(result.returncode, 127)
            self.assertIn("gh unavailable", result.stderr)
        with patch("packet.github_repo_slug", return_value="example/repo"), patch(
            "packet.gh_api",
            return_value=subprocess.CompletedProcess(["gh", "api"], 0, "__UNEXPECTED_PAGE__\n", ""),
        ):
            _, error, _ = open_pr_file_lists(Path("/tmp/repo"))
            self.assertIn("ambiguous REST pulls response", error)

    def test_packet_is_draft_and_unknown_github_state_is_not_no_overlap(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            target = repo / "oversized.txt"
            target.write_text("x\n" * 601, encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "oversized.txt"], check=True)
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(repo),
                    "-c",
                    "user.name=Tooling Test",
                    "-c",
                    "user.email=tooling@example.invalid",
                    "commit",
                    "-m",
                    "fixture",
                ],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            with patch("packet.open_pr_file_lists", return_value=({}, "REST unavailable", "gh api REST")):
                output, invalid = build_packet(repo, ["oversized.txt"])
            self.assertFalse(invalid)
            self.assertIn("# DRAFT", output)
            self.assertIn("601 physical lines", output)
            self.assertIn("WARNING: oversized", output)
            self.assertIn("ISSUE_NUMBER", output)
            self.assertIn("TASK_CODE", output)
            self.assertIn("Regression evidence", output)
            self.assertIn("GitHub overlap status: **UNKNOWN**", output)
            self.assertIn("Do not infer no overlap", output)


if __name__ == "__main__":
    unittest.main()
