"""Regression tests for first-pass CLI and pull URL boundaries."""
import unittest

from sup.tests import test_tooling_first_pass as shared


class ToolingFirstPassCli(unittest.TestCase):
    def setUp(self):
        self.fixture = shared.ToolingFirstPass("test_report_counts_exact")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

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
            "x",
            "1_20261201T010000Z.json",
            "1-20261201t010000Z.json",
            "1-20261201T010000z.json",
            "1-20261201 010000Z.json",
            "1-202612010T010000Z.json",
            "1-20261201T0100000Z.json",
            "1-20261201T010000Z.jsonx",
            "1-20261201T010000Z.json.extra",
            "120261201T010000Z.json",
        )
        for name in ignored_names:
            (self.fixture.results / name).write_text("not json", encoding="utf-8")

        result = self.fixture.run_report(
            "20260101T000000Z",
            "20270101T000000Z",
        )

        self.assertEqual((result["attempted"], result["ignored_files"]), (4, len(ignored_names)))

    def test_ascii_grammar_and_filename_near_misses(self):
        stamp = "20261201T010000Z"
        for codepoint in range(128):
            character = chr(codepoint)
            result = shared.first_pass._result_name(f"{character}-{stamp}.json")
            self.assertEqual(result is not None, character in "0123456789", repr(character))
            for value, position, accepted in ((f"1-{stamp}.json", 1, "-"),
                                              (f"1-{stamp}.json", 10, "T"),
                                              (f"1-{stamp}.json", 17, "Z"),
                                              (f"1-{stamp}.json", 18, ".")):
                candidate = value[:position] + character + value[position + 1:]
                self.assertEqual(
                    shared.first_pass._result_name(candidate) is not None,
                    character == accepted,
                    repr(candidate),
                )
        self.assertIsNone(shared.first_pass._result_name(f"١-{stamp}.json"))
        for index, character in enumerate(stamp):
            if character.isdigit():
                changed = stamp[:index] + "١" + stamp[index + 1:]
                self.assertIsNone(shared.first_pass._result_name(f"1-{changed}.json"))
                with self.assertRaises(shared.first_pass.Refusal) as caught:
                    shared.first_pass._stamp(changed)
                self.assertEqual(str(caught.exception), "stamp must be YYYYMMDDTHHMMSSZ")
        for index in (*range(8), *range(9, 15)):
            for codepoint in range(128):
                changed = stamp[:index] + chr(codepoint) + stamp[index + 1:]
                syntax_error = chr(codepoint) not in "0123456789"
                try:
                    shared.first_pass._stamp(changed)
                except shared.first_pass.Refusal as error:
                    self.assertEqual(str(error) == "stamp must be YYYYMMDDTHHMMSSZ", syntax_error)
                else:
                    self.assertFalse(syntax_error)
        for name in (
            f"1-{stamp}",
            f"1-{stamp[:-1]}",
            f"1-{stamp}.jso",
            f"1-{stamp[:-1]}.json",
            f"1-{stamp}.x",
            f"1-{stamp}x",
            f"1-{stamp[:-1]}x.json",
            f"1-{stamp[:-1]}Zx",
        ):
            self.assertIsNone(shared.first_pass._result_name(name))
        arabic_stamp = "٢٠٢٦١٢٠١T٠١٠٠٠٠Z"
        for changed in (stamp[:8] + " " + stamp[9:], stamp[:-1], stamp + "Z", arabic_stamp):
            with self.assertRaises(shared.first_pass.Refusal) as caught:
                shared.first_pass._stamp(changed)
            self.assertEqual(str(caught.exception), "stamp must be YYYYMMDDTHHMMSSZ")
        for changed in (stamp[:-1] + "z", stamp[:8] + "t" + stamp[9:],
                        stamp[:-1] + "0Z", stamp[:-2] + "ZZ"):
            with self.assertRaises(shared.first_pass.Refusal) as caught:
                shared.first_pass._stamp(changed)
            self.assertEqual(str(caught.exception), "stamp must be YYYYMMDDTHHMMSSZ")

    def test_pull_number_requires_exact_path_shape(self):
        for url in (
            "https://host/o/r/pull",
            "https://host/o/r/pull/1/files",
            "https://host/o/r/pulls/1",
            "https://host/o/r/x/pull/1",
            "https://host/o/r/pull/1/",
            "https://host/o/r/PULL/1",
            "https://host/o/r/pull/١",
        ):
            with self.subTest(url=url):
                self.assertIsNone(shared.first_pass._pull_number(url))
        self.assertEqual(shared.first_pass._pull_number("https://host/o/r/pull/01"), "01")

    def test_head_and_commit_sha_fullmatch_are_independent(self):
        self.fixture.add_row(
            "1", "20261201T000100Z", outcome="success", pr_url="https://host/o/r/pull/1"
        )
        for field in ("head", "sha"):
            facts = {
                "state": "closed",
                "merged": True,
                "head": shared.SHA_A,
                "commits": [{"sha": shared.SHA_A, "author": "tooling-pilot"}],
            }
            target = facts if field == "head" else facts["commits"][0]
            target[field] = shared.SHA_A + "0"
            self.fixture.pull_data["1"] = facts
            self.fixture.write_pulls()
            with self.assertRaises(shared.first_pass.Refusal) as caught:
                shared.first_pass.report(
                    self.fixture.results, self.fixture.pulls, shared.SINCE, shared.UNTIL
                )
            self.assertEqual(str(caught.exception), "pull facts 1 has invalid shape")

    def test_single_commit_sha_requires_exact_case_and_all_40_digits(self):
        self.fixture.add_row(
            "1", "20261201T000100Z", outcome="success", pr_url="https://host/o/r/pull/1"
        )
        for sha in (shared.SHA_A[:-1] + "b", shared.SHA_A.upper()):
            self.fixture.add_pull(1, head=shared.SHA_A, commits=[
                {"sha": sha, "author": "tooling-pilot"},
            ])
            self.assertEqual(self.fixture.run_report()["pr_outcomes"]["merged_later_commits"], 1)

    def test_first_pass_author_is_an_exact_match(self):
        for author in ("tooling-pilot-2", "Tooling-Pilot", "tooling-pilot ",
                       "prefix-tooling-pilot", ""):
            self.fixture.add_row(
                "1", "20261201T000100Z", outcome="success", pr_url="https://host/o/r/pull/1"
            )
            self.fixture.add_pull(1, commits=[{"sha": shared.SHA_A, "author": author}])
            result = self.fixture.run_report()
            self.assertEqual(result["pr_outcomes"]["merged_first_pass"], 0)
            self.assertEqual(result["pr_outcomes"]["merged_later_commits"], 1)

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

    def test_cli_keeps_seconds_and_json_formatting(self):
        self.fixture.write_pulls()
        result = self.fixture.run_cli([
            "--since", "20261201T000001Z", "--until", "20261201T000002Z",
        ])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(shared.json.loads(result.stdout)["window"], {
            "since": "20261201T000001Z", "until": "20261201T000002Z",
        })
        self.assertEqual(result.stdout.splitlines()[:2], ["{", '  "attempted": 0,'])

    def test_unmerged_empty_commits_and_extra_keys_are_valid(self):
        self.fixture.add_row("1", "20261201T000100Z", outcome="success",
                             pr_url="https://host/o/r/pull/1")
        self.fixture.pull_data["1"] = {
            "state": "closed", "merged": False, "head": shared.SHA_A, "commits": [], "x": "",
        }
        self.assertEqual(self.fixture.run_report()["pr_outcomes"]["closed"], 1)
        self.fixture.pull_data["1"]["commits"] = [{
            "sha": shared.SHA_A, "author": "", "x": "",
        }]
        self.assertEqual(self.fixture.run_report()["pr_outcomes"]["closed"], 1)


if __name__ == "__main__":
    unittest.main()
