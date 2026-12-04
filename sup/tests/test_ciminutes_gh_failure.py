"""Refuse failed and malformed GitHub API pages without leaking output."""
import contextlib
import importlib
import io
import json
import runpy
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "sup" / "ciminutes.py"


def load_script(argv):
    with patch.dict(sys.modules):
        for name in list(sys.modules):
            if name == "sup" or name.startswith("sup."):
                del sys.modules[name]
        with patch.object(sys, "path", [str(ROOT), *sys.path]):
            importlib.import_module("sup")
            importlib.import_module("sup.engine.pilot_profile")
            with patch.object(sys, "argv", argv):
                return runpy.run_path(str(SCRIPT))


class GhResponseTest(unittest.TestCase):
    def load_gh(self):
        namespace = load_script([str(SCRIPT), "2999-01-01T00:00:00Z"])
        return namespace["gh"]

    def test_gh_passes_strict_utf8_to_subprocess(self):
        gh = self.load_gh()
        with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0, "[]", "")) as run:
            self.assertEqual(gh("runs"), [])
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertNotIn("text", run.call_args.kwargs)

    def test_nonzero_response_uses_fixed_error_without_stderr(self):
        gh = self.load_gh()
        result = subprocess.CompletedProcess([], 1, "", "SECRET stderr")
        with patch("subprocess.run", return_value=result):
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API request failed")
        self.assertNotIn("SECRET", str(raised.exception))

    def test_nonzero_json_page_refuses(self):
        gh = self.load_gh()
        result = subprocess.CompletedProcess([], 1, "[]", "")
        with patch("subprocess.run", return_value=result):
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API request failed")

    def test_returncode_two_with_list_response_refuses(self):
        gh = self.load_gh()
        result = subprocess.CompletedProcess([], 2, '[{"workflow_runs": []}]', "")
        with patch("subprocess.run", return_value=result) as run:
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API request failed")
        self.assertEqual(
            run.call_args.args[0],
            ["gh", "api", "--paginate", "--slurp", "runs"],
        )

    def test_empty_success_body_refuses(self):
        self.assert_invalid("")

    def test_invalid_json_refuses_with_fixed_error(self):
        self.assert_invalid("not json SECRET")

    def test_bom_json_refuses(self):
        self.assert_invalid("\ufeff[]")

    def test_invalid_utf8_inside_json_string_refuses(self):
        self.assert_child_bytes(b'["bad\xff"]')

    def test_invalid_utf8_stderr_refuses(self):
        self.assert_child_stderr_bytes(b"SECRET\xff")

    def test_valid_utf8_json_string_is_accepted(self):
        self.assert_child_bytes_accepted('["café"]'.encode("utf-8"))

    def test_utf16_child_output_refuses(self):
        self.assert_child_bytes("[]".encode("utf-16"))

    def test_non_list_roots_refuse(self):
        for value in ("{}", "null", "1"):
            with self.subTest(value=value):
                self.assert_invalid(value)

    def test_deep_json_refuses_without_recursion_error(self):
        self.assert_invalid("[" * 100000 + "]" * 100000)

    def assert_invalid(self, stdout):
        gh = self.load_gh()
        result = subprocess.CompletedProcess([], 0, stdout, "SECRET stderr")
        with patch("subprocess.run", return_value=result):
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API response invalid")
        self.assertNotIn("SECRET", str(raised.exception))

    def assert_child_bytes(self, content):
        gh = self.load_gh()
        code = "import sys\nsys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))"
        original_run = subprocess.run

        def run_child(args, **kwargs):
            return original_run([sys.executable, "-c", code, content.hex()], **kwargs)

        with patch("subprocess.run", side_effect=run_child) as run:
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API response invalid")
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertNotIn("text", run.call_args.kwargs)

    def assert_child_stderr_bytes(self, content):
        gh = self.load_gh()
        code = "import sys\nsys.stderr.buffer.write(bytes.fromhex(sys.argv[1]))"
        original_run = subprocess.run

        def run_child(args, **kwargs):
            return original_run([sys.executable, "-c", code, content.hex()], **kwargs)

        with patch("subprocess.run", side_effect=run_child) as run:
            with self.assertRaises(RuntimeError) as raised:
                gh("runs")
        self.assertEqual(str(raised.exception), "gh API response invalid")
        self.assertNotIn("SECRET", str(raised.exception))
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertNotIn("text", run.call_args.kwargs)

    def assert_child_bytes_accepted(self, content):
        gh = self.load_gh()
        code = "import sys\nsys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))"
        original_run = subprocess.run

        def run_child(args, **kwargs):
            return original_run([sys.executable, "-c", code, content.hex()], **kwargs)

        with patch("subprocess.run", side_effect=run_child) as run:
            self.assertEqual(gh("runs"), ["café"])
        self.assertEqual(run.call_args.kwargs["encoding"], "utf-8")
        self.assertNotIn("text", run.call_args.kwargs)


class GhCallerTest(unittest.TestCase):
    def test_caller_success_uses_hourly_and_executor_paths(self):
        now = datetime.utcnow()
        start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
        hours = 0
        def run(args, **kwargs):
            nonlocal hours
            path = args[-1]
            if "/jobs?" in path:
                body = json.dumps([{"jobs": []}])
            else:
                hours += 1
                body = json.dumps([{"workflow_runs": [{"id": hours, "name": "wf",
                                                           "conclusion": "success"}]}])
            return subprocess.CompletedProcess(args, 0, body, "")
        saved = sys.argv
        sys.argv = [str(SCRIPT), start.strftime("%Y-%m-%dT%H:%M:%SZ")]
        output = io.StringIO()
        try:
            with patch("subprocess.run", side_effect=run), contextlib.redirect_stdout(output):
                load_script([str(SCRIPT), start.strftime("%Y-%m-%dT%H:%M:%SZ")])
        finally:
            sys.argv = saved
        self.assertEqual(hours, 2)
        self.assertIn("TOTAL_MIN", output.getvalue())

    def test_caller_failure_aborts_report_without_retry_or_partial_output(self):
        now = datetime.utcnow()
        start = now.replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)
        calls = 0
        def run(args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                body = '[{"workflow_runs": []}]'
                return subprocess.CompletedProcess(args, 0, body, "")
            return subprocess.CompletedProcess(args, 1, "", "SECRET stderr")
        saved = sys.argv
        sys.argv = [str(SCRIPT), start.strftime("%Y-%m-%dT%H:%M:%SZ")]
        output = io.StringIO()
        try:
            with patch("subprocess.run", side_effect=run), contextlib.redirect_stdout(output):
                with self.assertRaises(RuntimeError) as raised:
                    load_script([str(SCRIPT), start.strftime("%Y-%m-%dT%H:%M:%SZ")])
        finally:
            sys.argv = saved
        self.assertEqual(str(raised.exception), "gh API request failed")
        self.assertEqual(calls, 2)
        self.assertNotIn("TOTAL_MIN", output.getvalue())
        self.assertNotIn("SECRET", output.getvalue())


if __name__ == "__main__":
    unittest.main()
