"""Contract tests for the offline first-pass report."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SUP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SUP))
from engine import first_pass


SINCE = "20261201T000000Z"
UNTIL = "20261202T000000Z"
SHA_A = "a" * 40
SHA_B = "b" * 40


class ToolingFirstPass(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.results = self.root / "results"
        self.results.mkdir()
        self.pulls = self.root / "pulls.json"
        self.pull_data = {}

    def tearDown(self):
        self.temp.cleanup()

    def add_row(self, issue, stamp, outcome="failure", reason=None, pr_url=None):
        row = {"outcome": outcome}
        if reason is not None:
            row["reason"] = reason
        if pr_url is not None:
            row["pr_url"] = pr_url
        path = self.results / f"{issue}-{stamp}.json"
        path.write_text(json.dumps(row), encoding="utf-8")
        return path

    def add_pull(self, number, state="closed", merged=True, head=SHA_A, commits=None):
        self.pull_data[str(number)] = {
            "state": state,
            "merged": merged,
            "head": head,
            "commits": commits if commits is not None else [{"sha": head, "author": "tooling-pilot"}],
        }

    def write_pulls(self):
        self.pulls.write_text(json.dumps(self.pull_data), encoding="utf-8")

    def run_report(self, since=SINCE, until=UNTIL):
        self.write_pulls()
        return first_pass.report(self.results, self.pulls, since, until)

    def test_report_counts_exact(self):
        for index, reason in enumerate((
            "task_setup_failed", "plan_failed", "implementation_failed", "gate_failed",
            "publish_failed", "unexpected_stop", "touched a file outside the allowed list",
        )):
            self.add_row("1", f"20261201T01000{index}Z", reason=reason)
        self.add_row("2", "20261201T010100Z", outcome="success", pr_url="https://host/o/r/pull/1")
        self.add_pull(1)
        self.add_row("3", "20261201T010200Z", outcome="success", pr_url="https://host/o/r/pull/2")
        self.add_pull(2, head=SHA_B, commits=[{"sha": SHA_A, "author": "tooling-pilot"},
                                               {"sha": SHA_B, "author": "tooling-pilot"}])
        self.add_row("4", "20261201T010300Z", outcome="success", pr_url="https://host/o/r/pull/3")
        self.add_pull(3, commits=[{"sha": SHA_A, "author": "human"}])
        self.add_row("5", "20261201T010400Z", outcome="success", pr_url="https://host/o/r/pull/4")
        self.add_pull(4, head=SHA_B, commits=[{"sha": SHA_A, "author": "tooling-pilot"}])
        self.add_row("6", "20261201T010500Z", outcome="success", pr_url="https://host/o/r/5")
        self.add_row("6", "20261201T010600Z", outcome="success", pr_url="https://host/o/r/pull/99")
        self.add_row("7", "20261201T010700Z", outcome="success", pr_url="https://host/o/r/pull/6")
        self.add_pull(6, state="open", merged=False)
        self.add_row("8", "20261201T010800Z", outcome="success", pr_url="https://host/o/r/pull/7")
        self.add_pull(7, merged=False)
        (self.results / "notes.txt").write_text("ignored")
        (self.results / "1-20261201T010900X.json").write_text("ignored")
        data = self.run_report()
        self.assertEqual(data["attempted"], 15)
        self.assertEqual(data["issues"], 8)
        self.assertEqual(data["first_pass"], 1)
        self.assertEqual(data["first_pass_pct"], 6.7)
        self.assertEqual(data["failed_before_pr"], {reason: 1 for reason in (
            "task_setup_failed", "plan_failed", "implementation_failed", "gate_failed",
            "publish_failed", "unexpected_stop", "touched a file outside the allowed list",
        )})
        self.assertEqual(data["pr_outcomes"], {
            "merged_first_pass": 1, "merged_later_commits": 3, "open": 1,
            "closed": 1, "no_pull_facts": 2,
        })
        self.assertEqual(data["merged"], 4)
        self.assertEqual(data["merged_without_fix_pct"], 25.0)
        self.assertEqual(data["ignored_files"], 2)
        cli = self.run_cli()
        self.assertEqual(cli.returncode, 0, cli.stderr)
        self.assertEqual(json.loads(cli.stdout), data)

    def test_window_boundaries(self):
        self.add_row("1", SINCE)
        self.add_row("2", "20261201T120000Z")
        self.add_row("3", UNTIL)
        result = self.run_report()
        self.assertEqual((result["attempted"], result["issues"]), (2, 2))

    def test_empty_window(self):
        result = self.run_report("20261203T000000Z", "20261204T000000Z")
        self.assertEqual(result["attempted"], 0)
        self.assertIsNone(result["first_pass_pct"])
        self.assertIsNone(result["merged_without_fix_pct"])
        with self.assertRaisesRegex(first_pass.Refusal, "^results directory unreadable$"):
            first_pass.report(self.root / "missing", self.pulls, SINCE, UNTIL)

    def test_result_shape_refusals(self):
        path = self.add_row("1", "20261201T000100Z")
        path.write_text('{"outcome":"weird"}', encoding="utf-8")
        self.write_pulls()
        with self.assertRaisesRegex(first_pass.Refusal,
                                    r"^task result 1-20261201T000100Z\.json has invalid shape$"):
            first_pass.report(self.results, self.pulls, SINCE, UNTIL)

    def test_pull_shape_refusals(self):
        self.add_row("1", "20261201T000100Z", outcome="success",
                     pr_url="https://host/o/r/pull/1")
        self.pull_data["1"] = {"state": "closed", "merged": True, "head": SHA_A,
                                "commits": [{"sha": SHA_A}]}
        self.pull_data["unused"] = "bad but unreferenced"
        self.write_pulls()
        with self.assertRaisesRegex(first_pass.Refusal, "^pull facts 1 has invalid shape$"):
            first_pass.report(self.results, self.pulls, SINCE, UNTIL)

    def run_cli(self, extra=None):
        args = [sys.executable, "-B", str(SUP / "engine" / "first_pass.py"),
                "--results-dir", str(self.results), "--pulls", str(self.pulls),
                "--since", SINCE, "--until", UNTIL]
        if extra:
            args.extend(extra)
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        return subprocess.run(args, cwd=self.root, env=env, text=True,
                              capture_output=True, timeout=20)

    def test_cli_refusals(self):
        self.write_pulls()
        result = self.run_cli(["--until", SINCE])
        self.assertEqual(result.returncode, 2)
        self.assertIn("first-pass report refused: window since must be before until", result.stderr)

    def test_bounded_reads(self):
        from scope_production.storage import read_regular
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for cap in (first_pass.RESULT_LIMIT, first_pass.PULLS_LIMIT):
                path = root / f"cap-{cap}"
                path.write_bytes(b"x" * cap)
                self.assertEqual(len(read_regular(path, cap)), cap)
                path.write_bytes(b"x" * (cap + 1))
                with self.assertRaises(ValueError):
                    read_regular(path, cap)
            fifo = root / "peerless"
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                read_regular(fifo, 8)


if __name__ == "__main__":
    unittest.main()
