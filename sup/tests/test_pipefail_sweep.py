import subprocess
import unittest
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parents[2]


class PipefailSweep(unittest.TestCase):
    def run_bash(self, script):
        return subprocess.run(
            ["bash", "-o", "pipefail", "-c", script],
            cwd=ROOT,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_receipt_sort_reads_large_input_and_keeps_first_80(self):
        rows = "".join(f"{n:04d}\t" + "x" * 2048 + "\n" for n in range(100))
        with tempfile.NamedTemporaryFile(mode="w+") as source:
            source.write(rows)
            source.flush()
            result = self.run_bash(f"sort -n {source.name} | sed -n '1,80p'")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "".join(rows.splitlines(keepends=True)[:80]))

    def test_first_line_extractors_consume_large_input(self):
        result = self.run_bash("python3 -c 'import sys; sys.stdout.write(\"match\\n\" + \"x\"*200000 + \"\\n\")' | sed -n '1p'")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "match\n")

    def test_variable_search_uses_here_string(self):
        result = self.run_bash("PAYLOAD=$(python3 -c 'import sys; sys.stdout.write(\"RESULT: CLEAR\\n\" + \"x\"*200000)'); grep -qE '^RESULT: CLEAR( \\(|$)' <<<\"$PAYLOAD\"")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_source_has_no_early_exit_consumers_on_changed_paths(self):
        expected = {
            "sup/ledger-approval-check.sh": "grep -oP ' Question: «\\K[^»]+(?=» Answer verbatim: «)' | sed -n '1p'",
            "sup/receipt-audit.sh": "sort -n \"$out\" | sed -n '1,80p'",
            "sup/final-state-body.sh": "file_list=$(gh api",
            "sup/digest.sh": "sed -n '1p'",
            "sup/accept-packet.sh": "sed -n '1p' \"$snapshot\" | grep -q '^# PRIORITY TASK'",
            "sup/state-check.sh": "grep -v handled >/dev/null",
            "sup/queue-gate.sh": "grep -q '^RESULT: CONFLICT' <<<\"$out\"",
        }
        for path, fragment in expected.items():
            with self.subTest(path=path):
                self.assertIn(fragment, (ROOT / path).read_text())


if __name__ == "__main__":
    unittest.main()
