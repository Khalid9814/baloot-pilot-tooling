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
