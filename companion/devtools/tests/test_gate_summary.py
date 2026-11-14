"""Compact gate summary (Claude 2026-11-02, owner order to cut agent token use)."""
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gate  # noqa: E402
from gate import CommandResult, CommandSpec, bounded_excerpt, render_summary, run_spec  # noqa: E402


def spec(label, cmd):
    return CommandSpec(label=label, display=cmd, shell_command=cmd)


class SummaryTests(unittest.TestCase):
    def test_excerpt_keeps_head_and_tail_only(self):
        out = "\n".join(f"line {i}" for i in range(1000))
        ex = bounded_excerpt(out)
        self.assertEqual(len(ex), gate.EXCERPT_HEAD + gate.EXCERPT_TAIL + 1)
        self.assertEqual(ex[0], "line 0")
        self.assertEqual(ex[-1], "line 999")
        self.assertIn("lines omitted", ex[gate.EXCERPT_HEAD])

    def test_short_output_is_not_cut(self):
        self.assertEqual(bounded_excerpt("a\nb"), ["a", "b"])

    def test_summary_lists_every_command_and_excerpts_only_failures(self):
        ok = CommandResult(spec("ok", "true"), 0, 1.0, "PASS DETAIL SHOULD NOT APPEAR")
        nr = CommandResult(spec("skipped", "x"), None, 0.0, "NOT_RUN: reason")
        bad = CommandResult(spec("bad", "false"), 3, 2.0, "boom\n" * 3)
        text = render_summary("a" * 40, [ok, nr, bad], Path("/tmp/logs"), Path("/tmp/r.md"))
        self.assertIn("GATE EXIT CODE: 1 | commands 3 | failed 1 | NOT_RUN 1", text)
        self.assertIn("001 | 0 |", text)
        self.assertIn("002 | NOT_RUN |", text)
        self.assertIn("## FAILED 003 bad (exit 3)", text)
        self.assertNotIn("PASS DETAIL SHOULD NOT APPEAR", text)

    def test_summary_is_capped(self):
        many = [CommandResult(spec(f"f{i}", "false"), 1, 0.1, "x\n" * 100) for i in range(40)]
        text = render_summary("b" * 40, many, None, Path("/tmp/r.md"))
        self.assertLessEqual(len(text.splitlines()), gate.SUMMARY_MAX_LINES)
        self.assertIn("summary truncated", text)

    def test_failed_command_writes_full_log_and_prints_excerpt(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            cmd = "for i in $(seq 1 500); do echo row$i; done; exit 4"
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                result = run_spec(spec("noisy", cmd), Path(tmp), logs, 7)
            self.assertEqual(result.exit_code, 4)
            log = logs / "007-noisy.log"
            self.assertTrue(log.exists())
            self.assertIn("row500", log.read_text())
            self.assertIn("row250", log.read_text())
            printed = buf.getvalue()
            self.assertIn("FULL LOG:", printed)
            self.assertNotIn("row250", printed)
            self.assertIn("EXIT CODE: 4", printed)

    def test_full_output_escape_hatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "logs"
            logs.mkdir()
            cmd = "for i in $(seq 1 100); do echo row$i; done; exit 2"
            buf = io.StringIO()
            os.environ["GATE_FULL_OUTPUT"] = "1"
            try:
                with contextlib.redirect_stdout(buf):
                    run_spec(spec("noisy", cmd), Path(tmp), logs, 1)
            finally:
                os.environ.pop("GATE_FULL_OUTPUT")
            self.assertIn("row50", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
