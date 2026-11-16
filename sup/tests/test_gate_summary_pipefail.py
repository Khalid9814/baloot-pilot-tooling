"""Gate summaries retain their output and status under bash pipefail."""
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


class GateSummaryPipefailTests(unittest.TestCase):
    def run_gate(self, log, command):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "gate.log"
            path.write_text(log)
            result = subprocess.run(
                ["bash", "-o", "pipefail", "-c",
                 'source "$1"; ' + command, "bash",
                 str(ROOT / "gate-summary.sh"), str(path)],
                capture_output=True,
            )
        self.assertEqual(result.stderr, b"")
        return result, path

    def test_long_summary_succeeds_and_has_exactly_200_lines(self):
        # Far beyond a pipe buffer, so the former awk | head receives SIGPIPE.
        commands = ["check-%04d-" % i + "x" * 140 for i in range(2000)]
        log = "".join(f"### {cmd}\n### took 1s\n" for cmd in commands)
        result, path = self.run_gate(log, 'gate_summary "$2"')
        self.assertEqual(result.returncode, 0)
        expected = (
            "# Local CI gate summary: 2000 passed, 0 failed, 0 infrastructure\n"
            f"Full log (read only the section you need): {path}\n\n"
            + "".join(f"PASS      1s  {cmd[:150]}\n" for cmd in commands[:197])
        )
        self.assertEqual(result.stdout, expected.encode())
        self.assertEqual(len(result.stdout.splitlines()), 200)

    def test_short_summary_preserves_headers_classification_and_excerpts(self):
        output = [f"output {i}" for i in range(50)]
        log = (
            "### success\n### took 2s\n### broken\n"
            + "\n".join(output)
            + "\n### FAILED\n### took 3s\n"
            "### timed out\n### TIMEOUT\n### FAILED\n### took 2400s\n"
            "### gate lock wait\n### FAILED\n### took 4s\n"
        )
        result, path = self.run_gate(log, 'gate_summary "$2"')
        self.assertEqual(result.returncode, 0)
        expected = (
            "# Local CI gate summary: 1 passed, 1 failed, 2 infrastructure\n"
            f"Full log (read only the section you need): {path}\n\n"
            "PASS      2s  success\nFAIL      3s  broken\n"
            "INFRA  2400s  timed out\nINFRA     4s  gate lock wait\n\n"
            "# Failures (first 15 + last 25 lines each)\n## FAIL: broken\n"
            + "".join(f"  {line}\n" for line in output[:15])
            + f"  ... (10 lines omitted; full output in {path})\n"
            + "".join(f"  {line}\n" for line in output[-25:])
            + "## INFRA: timed out\n## INFRA: gate lock wait\n"
        )
        self.assertEqual(result.stdout, expected.encode())

    def test_large_summary_infra_only_and_real_failure(self):
        for real_failure in (False, True):
            with self.subTest(real_failure=real_failure):
                log = "### timeout\n### TIMEOUT\n### FAILED\n### took 2400s\n"
                if real_failure:
                    log += "### broken\n### FAILED\n### took 1s\n"
                log += "".join(
                    f"### check-{i}-{'x' * 140}\n### took 1s\n"
                    for i in range(2000)
                )
                result, _ = self.run_gate(log, 'gate_only_infra "$2"')
                self.assertEqual(result.returncode, int(real_failure))
                self.assertEqual(result.stdout, b"")



    def test_infra_checks_do_not_sigpipe_with_oversized_summary(self):
        # Isolate the predicates with output larger than a normal pipe buffer.
        for real_failure in (False, True):
            with self.subTest(real_failure=real_failure):
                summary = "INFRA timeout\n"
                if real_failure:
                    summary += "FAIL broken\n"
                summary += ("PASS " + "x" * 140 + "\n") * 10000
                result, _ = self.run_gate(
                    summary,
                    'gate_summary() { cat "$1"; }; gate_only_infra "$2"',
                )
                self.assertEqual(result.returncode, int(real_failure))
                self.assertEqual(result.stdout, b"")

if __name__ == "__main__":
    unittest.main()
