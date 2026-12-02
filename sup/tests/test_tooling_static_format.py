"""Contract tests for the isolated static format gate."""

import importlib.util
import io
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
MODULE = ROOT / "sup" / "engine" / "static_format.py"
RULES = (
    "python format: added lines break the format rules (one statement per line, at most 120 characters, "
    "no semicolon-joined statements, no one-line compound statements)"
)
CANNOT_INSPECT = "python format guard could not inspect the diff"
USAGE = "usage: static_format.py GIT_ROOT BASE HEAD\n"

_spec = importlib.util.spec_from_file_location("tested_static_format", MODULE)
static_format = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(static_format)


class StaticFormatTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.repo = Path(self.temporary.name)
        self.git("init", "-q")
        self.git("config", "user.email", "test@example.invalid")
        self.git("config", "user.name", "Test")
        (self.repo / "sample.py").write_text("value = 1\n", encoding="utf-8")
        self.git("add", "sample.py")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(
            ["git", *args], cwd=self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def candidate(self, source):
        (self.repo / "sample.py").write_text(source, encoding="utf-8")
        self.git("add", "sample.py")
        return self.git("write-tree")

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", str(MODULE), *map(str, args)],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )

    def check_with_guard_output(self, output, returncode=1):
        completed = subprocess.CompletedProcess([], returncode, output, "")
        with patch.object(static_format.subprocess, "run", return_value=completed):
            return static_format.check(self.repo, "b", "h")

    def check_with_guard_bytes(self, output):
        def run_child(command, **options):
            decoded = output.decode(options["encoding"], options["errors"])
            return subprocess.CompletedProcess(command, 1, decoded, "")

        with patch.object(static_format.subprocess, "run", side_effect=run_child):
            return static_format.check(self.repo, "b", "h")

    def test_clean_tree_passes(self):
        tree = self.candidate("value = 2\n")
        self.assertEqual((0, ""), static_format.check(self.repo, self.base, tree))

    def test_findings_fail_with_one_line_reason(self):
        tree = self.candidate("value = 1; other = 2\n")
        code, reason = static_format.check(self.repo, self.base, tree)
        self.assertEqual(1, code)
        self.assertTrue(reason.startswith(RULES + ". Fix: sample.py:1:"))

    def test_width_limit_is_inclusive_at_120(self):
        tree = self.candidate("value = '" + "x" * 110 + "'\n")
        self.assertEqual(120, len((self.repo / "sample.py").read_text().rstrip("\n")))
        self.assertEqual((0, ""), static_format.check(self.repo, self.base, tree))

    def test_guard_failure_is_cannot_inspect(self):
        tree = self.candidate("def broken(:\n")
        self.assertEqual((2, CANNOT_INSPECT), static_format.check(self.repo, self.base, tree))

    def test_unexpected_guard_exit_code_is_cannot_inspect(self):
        completed = subprocess.CompletedProcess([], 3, "", "bad")
        with patch.object(static_format.subprocess, "run", return_value=completed):
            self.assertEqual((2, CANNOT_INSPECT), static_format.check(self.repo, "b", "h"))

    def test_signal_guard_exit_code_is_cannot_inspect(self):
        completed = subprocess.CompletedProcess([], -9, "", "")
        with patch.object(static_format.subprocess, "run", return_value=completed):
            self.assertEqual((2, CANNOT_INSPECT), static_format.check(self.repo, "b", "h"))

    def test_timeout_and_spawn_failure_are_cannot_inspect(self):
        for failure in (subprocess.TimeoutExpired("guard", 60), FileNotFoundError("python")):
            with self.subTest(failure=type(failure).__name__):
                with patch.object(static_format.subprocess, "run", side_effect=failure):
                    self.assertEqual((2, CANNOT_INSPECT), static_format.check(self.repo, "b", "h"))

    def test_findings_are_capped_and_counted(self):
        rows = "".join(f"file.py:{number}: bad\n" for number in range(12))
        completed = subprocess.CompletedProcess([], 1, rows, "")
        with patch.object(static_format.subprocess, "run", return_value=completed):
            code, reason = static_format.check(self.repo, "b", "h")
        self.assertEqual(1, code)
        self.assertEqual(10, reason.count("file.py:"))
        self.assertTrue(reason.endswith("and 2 more"))

    def test_findings_at_limit_have_no_remainder_text(self):
        rows = "".join(f"file.py:{number}: bad\n" for number in range(1, 11))
        code, reason = self.check_with_guard_output(rows)
        expected = RULES + ". Fix: " + " | ".join(
            f"file.py:{number}: bad" for number in range(1, 11)
        )
        self.assertEqual((1, expected), (code, reason))

    def test_one_finding_over_limit_is_counted_exactly(self):
        rows = "".join(f"file.py:{number}: bad\n" for number in range(1, 12))
        code, reason = self.check_with_guard_output(rows)
        shown = " | ".join(f"file.py:{number}: bad" for number in range(1, 11))
        expected = RULES + ". Fix: " + shown + " | and 1 more"
        self.assertEqual((1, expected), (code, reason))

    def test_small_findings_have_exact_reason_and_separator(self):
        output = "a.py:1: x\nb.py:2: y\nc.py:3: z\n"
        code, reason = self.check_with_guard_output(output)
        expected = RULES + ". Fix: a.py:1: x | b.py:2: y | c.py:3: z"
        self.assertEqual(1, code)
        self.assertEqual(expected, reason)

    def test_invalid_utf8_finding_bytes_are_replaced(self):
        code, reason = self.check_with_guard_bytes(b"sample.py:1: invalid \xff byte\n")
        expected = RULES + ". Fix: sample.py:1: invalid \ufffd byte"
        self.assertEqual((1, expected), (code, reason))

    def test_non_ascii_finding_text_is_preserved(self):
        code, reason = self.check_with_guard_bytes("sample.py:1: قيمة\n".encode("utf-8"))
        expected = RULES + ". Fix: sample.py:1: قيمة"
        self.assertEqual((1, expected), (code, reason))

    def test_blank_finding_lines_are_ignored(self):
        output = "a.py:1: x\n\nb.py:2: y\n"
        code, reason = self.check_with_guard_output(output)
        expected = RULES + ". Fix: a.py:1: x | b.py:2: y"
        self.assertEqual(1, code)
        self.assertEqual(expected, reason)

    def test_finding_text_is_neutralized(self):
        completed = subprocess.CompletedProcess([], 1, "x.py:1: @owner fixes #12\n", "")
        with patch.object(static_format.subprocess, "run", return_value=completed):
            _, reason = static_format.check(self.repo, "b", "h")
        self.assertNotIn("@owner", reason)
        self.assertNotIn("#12", reason)

    def test_guard_comes_from_the_engine_tree_not_the_candidate(self):
        planted = self.repo / "sup" / "ci"
        planted.mkdir(parents=True)
        marker = self.repo / "marker"
        (planted / "format_guard.py").write_text(
            "from pathlib import Path\nPath(" + repr(str(marker)) + ").touch()\n", encoding="utf-8"
        )
        tree = self.git("write-tree")
        static_format.check(self.repo, self.base, tree)
        self.assertFalse(marker.exists())

    def test_child_environment_is_minimal(self):
        completed = subprocess.CompletedProcess([], 0, "", "")
        with patch.dict(os.environ, {"PYTHONPATH": "/bad", "GIT_DIR": "/bad"}):
            with patch.object(static_format.subprocess, "run", return_value=completed) as run:
                static_format.check(self.repo, "b", "h")
        args, kwargs = run.call_args
        self.assertEqual([sys.executable, "-B", "-E", "-s"], args[0][:4])
        self.assertEqual(True, kwargs["capture_output"])
        self.assertEqual(True, kwargs["text"])
        self.assertEqual("utf-8", kwargs["encoding"])
        self.assertEqual("replace", kwargs["errors"])
        self.assertEqual({"PATH": os.environ.get("PATH", os.defpath), "GIT_NO_REPLACE_OBJECTS": "1"}, kwargs["env"])
        self.assertEqual(60, kwargs["timeout"])
        self.assertEqual(False, kwargs["check"])
        self.assertEqual(
            ["--git-root", str(self.repo), "--base", "b", "--head", "h"],
            args[0][-6:],
        )

    def test_child_path_uses_defpath_when_path_is_missing(self):
        completed = subprocess.CompletedProcess([], 0, "", "")
        with patch.dict(os.environ, clear=True):
            with patch.object(static_format.subprocess, "run", return_value=completed) as run:
                static_format.check(self.repo, "b", "h")
        self.assertEqual(os.defpath, run.call_args.kwargs["env"]["PATH"])

    def test_replace_refs_cannot_hide_a_violation(self):
        tree = self.candidate("value = 1; other = 2\n")
        self.git("commit", "-qm", "violation")
        violating_commit = self.git("rev-parse", "HEAD")
        self.git("replace", self.base, violating_commit)
        self.assertEqual(1, static_format.check(self.repo, self.base, tree)[0])

    def test_only_added_lines_are_judged(self):
        self.candidate("value = 1; other = 2\n")
        self.git("commit", "-qm", "old format violation")
        self.base = self.git("rev-parse", "HEAD")
        tree = self.candidate("value = 1; other = 2\nclean = 3\n")
        self.assertEqual((0, ""), static_format.check(self.repo, self.base, tree))

    def test_wrong_argument_count_prints_usage(self):
        for args in ((), ("a", "b"), ("a", "b", "c", "d")):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(2, result.returncode)
                self.assertEqual("", result.stdout)
                self.assertEqual(USAGE, result.stderr)

    def test_main_uses_passed_argv_and_writes_reason_to_stderr(self):
        reason = "format findings"
        stdout = io.StringIO()
        stderr = io.StringIO()
        with patch.object(static_format, "check", return_value=(1, reason)) as check:
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = static_format.main(["repo", "base", "head"])
        check.assert_called_once_with("repo", "base", "head")
        self.assertEqual((1, "", reason + "\n"), (code, stdout.getvalue(), stderr.getvalue()))

    def test_cli_writes_reason_to_stderr_only(self):
        tree = self.candidate("value = 1; other = 2\n")
        result = self.run_cli(self.repo, self.base, tree)
        self.assertEqual(1, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertEqual(
            RULES + ". Fix: sample.py:1: value = 1; other = 2\n",
            result.stderr,
        )

    def test_clean_cli_writes_nothing(self):
        tree = self.candidate("value = 2\n")
        result = self.run_cli(self.repo, self.base, tree)
        self.assertEqual(0, result.returncode)
        self.assertEqual("", result.stdout)
        self.assertEqual("", result.stderr)

    def test_helper_spec_without_spec_cannot_be_loaded(self):
        self.assert_helper_spec_failure(None)

    def test_helper_spec_without_loader_cannot_be_loaded(self):
        self.assert_helper_spec_failure(SimpleNamespace(loader=None))

    def assert_helper_spec_failure(self, helper_spec):
        module_spec = importlib.util.spec_from_file_location("reloaded_static_format", MODULE)
        module = importlib.util.module_from_spec(module_spec)
        with patch.object(importlib.util, "spec_from_file_location", return_value=helper_spec):
            with self.assertRaises(ImportError) as raised:
                module_spec.loader.exec_module(module)
        self.assertEqual("cannot load trusted tooling helper", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
