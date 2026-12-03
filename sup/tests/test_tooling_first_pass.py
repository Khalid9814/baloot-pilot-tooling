"""Contract tests for the offline first-pass report."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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

    def assert_refusal(self, message, callback):
        with self.assertRaises(first_pass.Refusal) as caught:
            callback()
        self.assertEqual(str(caught.exception), message)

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
        self.add_pull(4, commits=[{"sha": SHA_A, "author": "human"}])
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

    def test_merged_without_fix_rounding_uses_one_decimal(self):
        self.add_row("1", "20261201T010000Z", outcome="success",
                     pr_url="https://host/o/r/pull/1")
        self.add_pull(1)
        self.add_row("2", "20261201T010100Z", outcome="success",
                     pr_url="https://host/o/r/pull/2")
        self.add_pull(2, head=SHA_B, commits=[{"sha": SHA_A, "author": "tooling-pilot"},
                                               {"sha": SHA_B, "author": "tooling-pilot"}])
        self.add_row("3", "20261201T010200Z", outcome="success",
                     pr_url="https://host/o/r/pull/3")
        self.add_pull(3, head=SHA_B, commits=[{"sha": SHA_A, "author": "tooling-pilot"},
                                               {"sha": SHA_B, "author": "tooling-pilot"}])

        result = self.run_report()

        self.assertEqual(result["first_pass"], 1)
        self.assertEqual(result["merged"], 3)
        self.assertEqual(result["first_pass_pct"], 33.3)
        self.assertEqual(result["merged_without_fix_pct"], 33.3)

    def test_malformed_result_filenames_are_ignored(self):
        names = (
            "-20261201T010000Z.json",
            "1-.json",
            "1-20261201T010000Z.json.extra",
            "1-20261201T010000z.json",
        )
        for name in names:
            (self.results / name).write_text("not json", encoding="utf-8")

        result = self.run_report()

        self.assertEqual(result["attempted"], 0)
        self.assertEqual(result["issues"], 0)
        self.assertEqual(result["ignored_files"], len(names))

    def test_window_boundaries(self):
        self.add_row("1", SINCE)
        self.add_row("2", "20261201T120000Z")
        self.add_row("3", UNTIL)
        result = self.run_report()
        self.assertEqual((result["attempted"], result["issues"]), (2, 2))

    def test_window_boundary_flip_does_not_cancel(self):
        self.add_row("1", SINCE, reason="at-start")
        self.add_row("3", UNTIL, outcome="success")
        result = self.run_report()
        self.assertEqual(result["attempted"], 1)
        self.assertEqual(result["failed_before_pr"], {"at-start": 1})
        self.assertEqual(result["pr_outcomes"]["no_pull_facts"], 0)

    def test_window_boundaries_preserve_seconds(self):
        since = "20261201T000001Z"
        until = "20261202T000001Z"
        self.add_row("1", since)
        self.add_row("2", "20261202T000000Z")
        self.add_row("1", "20261201T000000Z")
        self.add_row("4", until)
        result = self.run_report(since, until)
        self.assertEqual((result["attempted"], result["issues"]), (2, 2))
        self.assertEqual(result["window"], {"since": since, "until": until})

    def test_pull_file_limits(self):
        self.add_row("1", "20261201T000100Z")
        self.pulls.write_bytes(b"{}" + b" " * (4096 - 2))
        result = first_pass.report(self.results, self.pulls, SINCE, UNTIL)
        self.assertEqual(result["attempted"], 1)
        self.pulls.write_bytes(b"{}" + b" " * (4097 - 2))
        self.assertEqual(
            first_pass.report(self.results, self.pulls, SINCE, UNTIL)["attempted"],
            1,
        )

        self.pulls.write_bytes(b"{}" + b" " * (4194304 - 2))
        result = first_pass.report(self.results, self.pulls, SINCE, UNTIL)
        self.assertEqual(result["attempted"], 1)
        self.pulls.write_bytes(b"{}" + b" " * (4194305 - 2))
        self.assert_refusal(
            "pull facts unreadable or over 4194304 bytes",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )

    def test_missing_cli_argument_refuses(self):
        self.write_pulls()
        result = self.run_cli(omit=("--until",))
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr.splitlines()[-1],
            "first_pass.py: error: the following arguments are required: --until",
        )

    def test_empty_window(self):
        result = self.run_report("20261203T000000Z", "20261204T000000Z")
        self.assertEqual(result["attempted"], 0)
        self.assertIsNone(result["first_pass_pct"])
        self.assertIsNone(result["merged_without_fix_pct"])
        self.add_row("1", "20261201T000100Z", outcome="success")
        self.assertEqual(self.run_report()["merged_without_fix_pct"], 0.0)
        for directory in (self.root / "missing", self.pulls):
            self.assert_refusal(
                "results directory unreadable",
                lambda: first_pass.report(directory, self.pulls, SINCE, UNTIL),
            )

    def test_result_shape_refusals(self):
        path = self.add_row("1", "20261201T000100Z")
        path.write_text('{"outcome":"weird"}', encoding="utf-8")
        self.write_pulls()
        self.assert_refusal(
            "task result 1-20261201T000100Z.json has invalid shape",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )

    def test_invalid_calendar_stamps_refuse(self):
        self.assert_refusal(
            "stamp must be YYYYMMDDTHHMMSSZ",
            lambda: first_pass._stamp("2026-12-01"),
        )
        for value in ("202612010T010000Z", "20261201T0100000Z", "20261201T010000z"):
            self.assert_refusal("stamp must be YYYYMMDDTHHMMSSZ", lambda: first_pass._stamp(value))
        self.assert_refusal(
            "stamp must be a valid UTC date and time",
            lambda: first_pass.report(self.results, self.pulls, "20261301T000000Z", UNTIL),
        )
        self.add_row("1", "20261301T000000Z")
        self.write_pulls()
        self.assert_refusal(
            "stamp must be a valid UTC date and time",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )

        result = self.run_cli()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            "first-pass report refused: stamp must be a valid UTC date and time\n",
        )

    def test_result_read_and_decode_refusals(self):
        expected = "task result 1-20261201T000100Z.json unreadable or over 4096 bytes"
        path = self.add_row("1", "20261201T000100Z")
        prefix = b'{"outcome":"failure","reason":"'
        suffix = b'"}'
        path.write_bytes(prefix + b"x" * (4096 - len(prefix) - len(suffix)) + suffix)
        self.write_pulls()
        self.assertEqual(
            first_pass.report(self.results, self.pulls, SINCE, UNTIL)["attempted"],
            1,
        )
        path.write_bytes(prefix + b"x" * (4097 - len(prefix) - len(suffix)) + suffix)
        self.assert_refusal(expected, lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL))

        path.unlink()
        path.mkdir()
        self.assert_refusal(expected, lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL))
        path.rmdir()

        path.write_text('{"outcome":"failure"}', encoding="utf-8")
        with patch("scope_production.storage.read_regular", side_effect=OSError("denied")):
            self.assert_refusal(
                expected,
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
        path.unlink()

        target = self.root / "target.json"
        target.write_text('{"outcome":"failure"}', encoding="utf-8")
        path.symlink_to(target)
        self.assert_refusal(expected, lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL))
        path.unlink()

        for raw in (b"\xff", b"{"):
            path.write_bytes(raw)
            self.assert_refusal(
                "task result 1-20261201T000100Z.json is not UTF-8 JSON",
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
        path.write_bytes(b'\xef\xbb\xbf{"outcome":"failure"}')
        self.assert_refusal(
            "task result 1-20261201T000100Z.json is not UTF-8 JSON",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )
        for raw in (b'{"outcome":"failure","reason":"\xff"}',
                    '{"outcome":"failure"}'.encode("utf-16")):
            path.write_bytes(raw)
            self.assert_refusal(
                "task result 1-20261201T000100Z.json is not UTF-8 JSON",
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
        self.assert_refusal(
            "task result 1-20261201T000100Z.json is not UTF-8 JSON",
            lambda: first_pass._decode(
                b"[" * 100000,
                "task result 1-20261201T000100Z.json is not UTF-8 JSON",
            ),
        )

    def test_json_non_finite_constants_refuse(self):
        path = self.add_row("1", "20261201T000100Z")
        self.write_pulls()
        for token in (b"NaN", b"Infinity", b"-Infinity"):
            with self.subTest(token=token):
                self.assert_refusal(
                    "invalid first-pass JSON",
                    lambda: first_pass._decode(
                        b'{"value":' + token + b"}",
                        "invalid first-pass JSON",
                    ),
                )
                path.write_bytes(b'{"outcome":"failure","reason":' + token + b"}")
                self.assert_refusal(
                    "task result 1-20261201T000100Z.json is not UTF-8 JSON",
                    lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
                )

        path.write_text(
            '{"outcome":"success","pr_url":"https://host/o/r/pull/1"}',
            encoding="utf-8",
        )
        for token in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(pull_constant=token):
                self.pulls.write_text('{"1":' + token + "}", encoding="utf-8")
                self.assert_refusal(
                    "pull facts is not UTF-8 JSON",
                    lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
                )

    def test_result_shape_refusals_cover_all_fields(self):
        path = self.add_row("1", "20261201T000100Z")
        self.write_pulls()
        invalid_rows = (
            b"[]",
            b'"x"',
            b'{"reason":"missing outcome"}',
        )
        for raw in invalid_rows:
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.assert_refusal(
                    "task result 1-20261201T000100Z.json has invalid shape",
                    lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
                )
        for field, outcome in (("reason", "failure"), ("pr_url", "success")):
            for value in (None, 0, 1, [], {}, False, 10**39):
                path.write_text(json.dumps({"outcome": outcome, field: value, "x": ""}), encoding="utf-8")
                self.assert_refusal(
                    "task result 1-20261201T000100Z.json has invalid shape",
                    lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
                )
        for outcome in (None, 0, 1, "", [], {}, False, 10**39, "x"):
            path.write_text(json.dumps({"outcome": outcome}), encoding="utf-8")
            self.assert_refusal(
                "task result 1-20261201T000100Z.json has invalid shape",
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
        for field, outcome in (("reason", "failure"), ("pr_url", "success")):
            path.write_text(json.dumps({"outcome": outcome, field: "", "x": ""}), encoding="utf-8")
            self.assertEqual(self.run_report()["attempted"], 1)

    def test_pull_shape_refusals_cover_all_fields(self):
        self.add_row("1", "20261201T000100Z", outcome="success",
                     pr_url="https://host/o/r/pull/1")
        self.write_pulls()
        valid_commit = {"sha": SHA_A, "author": "tooling-pilot"}
        missing = object()
        invalid_facts = []
        for field, values in {
            "state": (None, 0, 1, "", "merged", [], {}, False, 10**39, missing),
            "merged": (None, 0, 1, "", [], {}, 10**39, missing),
            "head": (None, 0, 1, "", [], {}, False, 10**39, missing),
            "commits": (None, 0, 1, "", {}, False, 10**39, missing),
        }.items():
            for value in values:
                facts = {"state": "closed", "merged": False, "head": SHA_A,
                         "commits": [valid_commit.copy()]}
                if value is missing:
                    facts.pop(field)
                else:
                    facts[field] = value
                invalid_facts.append(facts)
        invalid_facts.extend((
            {"state": "closed", "merged": True, "head": SHA_A, "commits": []},
            {"state": "closed", "merged": True, "head": SHA_A, "commits": [1]},
            {"state": "closed", "merged": True, "head": SHA_A, "commits": {}},
            [1],
        ))
        for field, values in {
            "sha": (None, 0, 1, "", "zz", [], {}, False, 10**39, missing),
            "author": (None, 0, 1, [], {}, False, 10**39, missing),
        }.items():
            for value in values:
                commit = {"sha": SHA_A, "author": "tooling-pilot"}
                if value is missing:
                    commit.pop(field)
                else:
                    commit[field] = value
                invalid_facts.append(
                    {"state": "closed", "merged": True, "head": SHA_A, "commits": [commit]}
                )
        for facts in invalid_facts:
            with self.subTest(facts=facts):
                self.pull_data["1"] = facts
                self.write_pulls()
                self.assert_refusal(
                    "pull facts 1 has invalid shape",
                    lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
                )

    def test_pull_file_read_decode_and_root_refusals(self):
        self.write_pulls()
        message = "pull facts unreadable or over 4194304 bytes"
        self.assert_refusal(
            message,
            lambda: first_pass.report(self.results, self.root / "missing.json", SINCE, UNTIL),
        )
        self.pulls.write_bytes(b"x" * 4194305)
        self.assert_refusal(message, lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL))
        self.pulls.write_bytes(b"\xff")
        self.assert_refusal(
            "pull facts is not UTF-8 JSON",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )
        self.pulls.write_text("[]", encoding="utf-8")
        self.assert_refusal(
            "pull facts has invalid shape",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )

    def test_out_of_window_result_is_skipped_before_read_and_validation(self):
        path = self.add_row("1", "20261130T235959Z")
        path.write_bytes(b"x" * 4097)
        self.write_pulls()
        from scope_production.storage import read_regular

        read_paths = []

        def track_read(read_path, limit):
            read_paths.append(Path(read_path))
            return read_regular(read_path, limit)

        with patch("scope_production.storage.read_regular", side_effect=track_read):
            result = first_pass.report(self.results, self.pulls, SINCE, UNTIL)
        self.assertEqual(result["attempted"], 0)
        self.assertEqual(result["ignored_files"], 0)
        self.assertEqual(read_paths, [self.pulls])

    def test_missing_failure_reason_and_pr_url_defaults(self):
        self.add_row("1", "20261201T000100Z")
        self.add_row("2", "20261201T000200Z", outcome="success")
        result = self.run_report()
        self.assertEqual(result["failed_before_pr"], {"unspecified": 1})
        self.assertEqual(result["pr_outcomes"]["no_pull_facts"], 1)
        self.add_row("1", "20261201T000100Z", reason="")
        self.assertEqual(self.run_report()["failed_before_pr"], {"": 1})

    def test_three_commits_with_head_first_are_later_commits(self):
        self.add_row("1", "20261201T000100Z", outcome="success",
                     pr_url="https://host/o/r/pull/1")
        self.add_pull(1, head=SHA_B, commits=[
            {"sha": SHA_B, "author": "tooling-pilot"},
            {"sha": SHA_A, "author": "tooling-pilot"},
            {"sha": SHA_A, "author": "tooling-pilot"},
        ])
        result = self.run_report()
        self.assertEqual(result["pr_outcomes"]["merged_first_pass"], 0)
        self.assertEqual(result["pr_outcomes"]["merged_later_commits"], 1)

    def test_malformed_pr_urls_have_no_pull_facts(self):
        urls = (
            "https://host/o/r/issues/1",
            "https://host/o/r/pull/1x",
            "https://host/o/r/pull/+1",
            "https://host//r/pull/1",
            "https://host/o//pull/1",
            "o/r/x/pull/1",
            "https://host/o/r/x/pull/1",
            "https://[broken/o/r/pull/1",
        )
        for index, url in enumerate(urls):
            with self.subTest(url=url):
                self.add_row(str(index), f"20261201T00010{index}Z", outcome="success", pr_url=url)
                self.add_pull(1)
        result = self.run_report()
        self.assertEqual(result["pr_outcomes"]["no_pull_facts"], len(urls))

    def test_explicit_null_pull_facts_refuse(self):
        self.add_row("1", "20261201T000100Z", outcome="success",
                     pr_url="https://host/o/r/pull/1")
        self.pull_data["1"] = None
        self.write_pulls()
        self.assert_refusal(
            "pull facts 1 has invalid shape",
            lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
        )

    def run_cli(self, extra=None, omit=(), timeout=20):
        args = [sys.executable, "-B", str(SUP / "engine" / "first_pass.py"),
                "--results-dir", str(self.results), "--pulls", str(self.pulls),
                "--since", SINCE, "--until", UNTIL]
        for option in omit:
            index = args.index(option)
            del args[index:index + 2]
        if extra:
            args.extend(extra)
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        return subprocess.run(args, cwd=self.root, env=env, text=True,
                              capture_output=True, timeout=timeout)

    def test_cli_refusals(self):
        self.write_pulls()
        result = self.run_cli(["--until", SINCE])
        self.assertEqual(result.returncode, 2)
        self.assertEqual(
            result.stderr,
            "first-pass report refused: window since must be before until\n",
        )
        import_path = ["external-first", "standard-library"]
        args = ["--results-dir", "unused", "--pulls", "unused", "--since", SINCE,
                "--until", UNTIL]
        with patch.object(first_pass, "report", return_value={}), patch("builtins.print"):
            with patch.object(first_pass.sys, "path", import_path):
                first_pass.main(args)
        self.assertEqual(import_path[0], str(SUP))

    def test_result_reads_refuse_non_regular_paths(self):
        target = self.root / "target.json"
        target.write_text('{"outcome":"failure"}', encoding="utf-8")
        path = self.results / "1-20261201T000100Z.json"
        for make_path in (
            lambda: path.symlink_to(target),
            lambda: path.symlink_to(self.root / "missing.json"),
            lambda: path.mkdir(),
        ):
            make_path()
            self.write_pulls()
            self.assert_refusal(
                "task result 1-20261201T000100Z.json unreadable or over 4096 bytes",
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()

    def test_pulls_reads_refuse_non_regular_paths(self):
        self.add_row("1", "20261201T000100Z")
        target = self.root / "target.json"
        target.write_text("{}", encoding="utf-8")
        for make_path in (
            lambda: self.pulls.symlink_to(target),
            lambda: self.pulls.symlink_to(self.root / "missing.json"),
            lambda: self.pulls.mkdir(),
        ):
            make_path()
            self.assert_refusal(
                "pull facts unreadable or over 4194304 bytes",
                lambda: first_pass.report(self.results, self.pulls, SINCE, UNTIL),
            )
            if self.pulls.is_dir():
                self.pulls.rmdir()
            else:
                self.pulls.unlink()

    def test_pull_fifo_cli_refuses_without_blocking(self):
        self.add_row("1", "20261201T000100Z")
        os.mkfifo(self.pulls)
        result = self.run_cli(timeout=3)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(
            result.stderr,
            "first-pass report refused: pull facts unreadable or over 4194304 bytes\n",
        )

    def test_result_fifo_cli_refuses_without_blocking(self):
        os.mkfifo(self.results / "1-20261201T000100Z.json")
        self.write_pulls()
        result = self.run_cli(timeout=3)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(
            result.stderr,
            "first-pass report refused: task result 1-20261201T000100Z.json "
            "unreadable or over 4096 bytes\n",
        )


if __name__ == "__main__":
    unittest.main()
