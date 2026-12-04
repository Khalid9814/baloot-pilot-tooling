"""Regression tests for first-pass mutation survivors."""
import unittest

from sup.tests import test_tooling_first_pass as shared


class FirstPassSurvivors(unittest.TestCase):
    def setUp(self):
        self.fixture = shared.ToolingFirstPass("test_report_counts_exact")
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)

    def test_pull_shape_rejects_unicode_sha_digits(self):
        facts = {"state": "closed", "merged": True, "head": shared.SHA_A,
                 "commits": [{"sha": shared.SHA_A, "author": "tooling-pilot"}]}
        changed = dict(facts, head="١" + shared.SHA_A[1:])
        self.assertFalse(shared.first_pass._pull_shape(changed))
        changed = dict(facts, commits=[{"sha": "١" + shared.SHA_A[1:], "author": "tooling-pilot"}])
        self.assertFalse(shared.first_pass._pull_shape(changed))

    def test_refusal_direct_base_is_valueerror(self):
        self.assertIs(shared.first_pass.Refusal.__base__, ValueError)

    def test_cli_since_requires_ascii_z(self):
        result = self.fixture.run_cli(["--since", "20261201T000000 "])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr.splitlines()[-1],
            "first_pass.py: error: argument --since: invalid _stamp value: '20261201T000000 '",
        )

    def test_pull_number_accepts_zero_and_nine(self):
        self.assertEqual(shared.first_pass._pull_number("https://host/o/r/pull/90"), "90")


if __name__ == "__main__":
    unittest.main()
