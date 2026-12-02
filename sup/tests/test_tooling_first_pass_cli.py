"""Regression tests for first-pass CLI and pull URL boundaries."""
import unittest

from sup.tests import test_tooling_first_pass as shared


class ToolingFirstPassCli(unittest.TestCase):
    def setUp(self):
        self.fixture = shared.ToolingFirstPass("test_report_counts_exact")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def test_non_numeric_pull_url_tail_has_no_pull_facts(self):
        self.fixture.add_row(
            "1",
            "20261201T000100Z",
            outcome="success",
            pr_url="https://host/o/r/pull/1x",
        )
        self.fixture.add_pull("1x")

        result = self.fixture.run_report()

        self.assertEqual(result["pr_outcomes"], {
            "merged_first_pass": 0,
            "merged_later_commits": 0,
            "open": 0,
            "closed": 0,
            "no_pull_facts": 1,
        })

    def test_result_filename_boundaries(self):
        stamps = (
            "20260103T000000Z",
            "20260405T010203Z",
            "20260718T040506Z",
            "20260929T070809Z",
        )
        for stamp in stamps:
            self.fixture.add_row("0123456789", stamp)
        ignored_names = (
            "1-20261201T000100ZXjson",
            "1X-20261201T010000Z.json",
            "1-20261X01T010000Z.json",
            "1-20261201T01X000Z.json",
        )
        for name in ignored_names:
            (self.fixture.results / name).write_text("not json", encoding="utf-8")

        result = self.fixture.run_report(
            "20260101T000000Z",
            "20270101T000000Z",
        )

        self.assertEqual((result["attempted"], result["ignored_files"]), (4, 4))

    def test_pull_url_number_boundaries(self):
        numbers = tuple(str(digit) for digit in range(10)) + ("10", "12")
        for index, number in enumerate(numbers):
            self.fixture.add_row(
                str(index + 1),
                f"20261201T0001{index:02d}Z",
                outcome="success",
                pr_url=f"https://host/o/r/pull/{number}",
            )
            self.fixture.add_pull(number)
        self.fixture.add_row("20", "20261201T000104Z", outcome="success",
                             pr_url="https://host/o/r/pull/")
        self.fixture.add_row("21", "20261201T000113Z", outcome="success",
                             pr_url="https://host/o/r/pull/1X")
        self.fixture.add_pull("1X")
        self.fixture.pull_data[""] = {
            "state": "closed",
            "merged": True,
            "head": shared.SHA_A,
            "commits": [{"sha": shared.SHA_A, "author": "tooling-pilot"}],
        }

        result = self.fixture.run_report()

        self.assertEqual(result["pr_outcomes"], {
            "merged_first_pass": 12,
            "merged_later_commits": 0,
            "open": 0,
            "closed": 0,
            "no_pull_facts": 2,
        })

    def test_unrecognized_pull_urls_ignore_empty_key(self):
        self.fixture.pull_data[""] = {
            "state": "closed",
            "merged": True,
            "head": shared.SHA_A,
            "commits": [{"sha": shared.SHA_A, "author": "tooling-pilot"}],
        }
        urls = ("https://host/o/r/pull/", "https://host/o/r/issue/1", "https://[")
        for index, url in enumerate(urls):
            self.fixture.add_row(
                str(index + 30),
                f"20261201T00010{index}Z",
                outcome="success",
                pr_url=url,
            )

        result = self.fixture.run_report()

        self.assertEqual(result["pr_outcomes"]["no_pull_facts"], 3)

    def test_sha_hex_alphabet_and_boundaries(self):
        valid_shas = (
            ("0123456789" * 4)[:40],
            ("abcdef" * 7)[:40],
            ("ABCDEF" * 7)[:40],
        )
        for index, sha in enumerate(valid_shas):
            with self.subTest(sha=sha):
                self.fixture.add_row(
                    str(index + 1),
                    f"20261201T00010{index}Z",
                    outcome="success",
                    pr_url=f"https://host/o/r/pull/{index + 1}",
                )
                self.fixture.add_pull(index + 1, head=sha)
        accepted = self.fixture.run_report()
        self.assertEqual(accepted["pr_outcomes"]["merged_first_pass"], 3)

        invalid_shas = []
        for character in ("g", "G", "X"):
            for position in (0, 20, 39):
                invalid_shas.append(shared.SHA_A[:position] + character + shared.SHA_A[position + 1:])
        invalid_shas.extend((shared.SHA_A[:-1], shared.SHA_A + "a"))
        for sha in invalid_shas:
            with self.subTest(sha=sha):
                self.fixture.pull_data["7"] = {
                    "state": "closed",
                    "merged": True,
                    "head": sha,
                    "commits": [{"sha": sha, "author": "tooling-pilot"}],
                }
                self.fixture.add_row(
                    "7",
                    "20261201T000200Z",
                    outcome="success",
                    pr_url="https://host/o/r/pull/7",
                )
                self.fixture.write_pulls()
                with self.assertRaises(shared.first_pass.Refusal) as caught:
                    shared.first_pass.report(
                        self.fixture.results,
                        self.fixture.pulls,
                        shared.SINCE,
                        shared.UNTIL,
                    )
                self.assertEqual(str(caught.exception), "pull facts 7 has invalid shape")

    def test_stamp_accepts_nines_in_calendar_and_clock(self):
        stamps = (
            "20260103T000000Z",
            "20260405T010203Z",
            "20260718T040506Z",
            "20260909T090909Z",
        )
        for stamp in stamps:
            with self.subTest(stamp=stamp):
                parsed = shared.first_pass._stamp(stamp)
                self.assertEqual(parsed.strftime("%Y%m%dT%H%M%SZ"), stamp)

    def test_stamp_refuses_foreign_character_with_exact_message(self):
        for stamp in ("20261201T01X000Z", "202X1201T010000Z"):
            with self.subTest(stamp=stamp):
                with self.assertRaises(shared.first_pass.Refusal) as caught:
                    shared.first_pass._stamp(stamp)

                self.assertEqual(str(caught.exception), "stamp must be YYYYMMDDTHHMMSSZ")

    def test_cli_requires_results_pulls_and_since(self):
        cases = (
            (
                "--results-dir",
                "first_pass.py: error: the following arguments are required: --results-dir",
            ),
            (
                "--pulls",
                "first_pass.py: error: the following arguments are required: --pulls",
            ),
            (
                "--since",
                "first_pass.py: error: the following arguments are required: --since",
            ),
        )
        for option, expected_error in cases:
            with self.subTest(option=option):
                result = self.fixture.run_cli(omit=(option,))
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stderr.splitlines()[-1], expected_error)


if __name__ == "__main__":
    unittest.main()
