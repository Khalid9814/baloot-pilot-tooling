import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[2]
DEVTOOLS = ROOT / "devtools"
sys.path.insert(0, str(DEVTOOLS))
sys.path.insert(0, str(ROOT / "conductor"))


class AppliedProposalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        patch_root = Path(cls.temp.name)
        (patch_root / "devtools").mkdir()
        shutil.copy2(DEVTOOLS / "overlapcheck.py", patch_root / "devtools/overlapcheck.py")
        result = subprocess.run(
            ["patch", "-p1", "-i", str(DEVTOOLS / "overlapcheck-packet-markers-proposal.patch")],
            cwd=patch_root, capture_output=True, text=True, check=False,
        )
        if result.returncode != 0:
            raise AssertionError(f"proposal patch failed to apply: {result.stdout}{result.stderr}")
        proposed_path = patch_root / "devtools/overlapcheck.py"
        spec = importlib.util.spec_from_file_location("overlapcheck_proposed", proposed_path)
        cls.proposed = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = cls.proposed
        spec.loader.exec_module(cls.proposed)
        cls.patch_root = patch_root
        cls.proposed.TASK_RESULTS_DIR = patch_root
        for name in ("RETIREMENTS_PATH", "RELEASES_PATH", "CLAIM_PATHS_PATH"):
            path = patch_root / "devtools" / (name.lower().replace("_path", "") + ".json")
            path.write_text("{}\n", encoding="utf-8")
            setattr(cls.proposed, name, path)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def marker(self, task="T-1", paths=None):
        return "<!-- baloot-packet:v1 " + json.dumps({
            "task": task, "expected_files": paths or ["src/extensionless"],
        }, separators=(",", ":")) + " -->"

    def test_applied_patch_reads_marker_paths_and_task_identity(self):
        body = self.marker() + '\n## READY-NOW - T-1\nEXPECTED_FILES: ["src/forged"]'
        self.assertEqual(self.proposed.expected_files(body), {"src/extensionless"})
        self.assertEqual(self.proposed.task_ids(body), {"t-1"})
        self.assertEqual(self.proposed.self_named_tasks(body), {"t-1"})

    def test_applied_patch_never_treats_decision_marker_as_claim(self):
        body = '<!-- baloot-decision:v1 -->\n## Decision — D-1\n\nThe decision is recorded.'
        with self.assertRaisesRegex(self.proposed.ClaimParseError, "decision record is not a claim"):
            self.proposed.expected_files(body)
        self.assertFalse(self.proposed.packet_evidence(body))
        fenced = body + '\n```text\nEXPECTED_FILES: ["src/example"]\n```'
        with self.assertRaisesRegex(self.proposed.ClaimParseError, "decision record is not a claim"):
            self.proposed.expected_files(fenced)

    def test_applied_patch_ignores_markers_inside_code_and_quotes(self):
        legacy = 'TASK_CODE: T-1\nSTATUS: READY-NOW\nEXPECTED_FILES: ["src/legacy"]'
        for body in (legacy + '\n```\n<!-- baloot-decision:v1 -->\n```',
                     legacy + '\n> <!-- baloot-decision:v1 -->'):
            with self.subTest(body=body):
                self.assertEqual(self.proposed.expected_files(body), {"src/legacy"})

    def test_applied_patch_converts_malformed_markers_to_claim_parse_error(self):
        for body in ('<!-- baloot-packet:v1 not-json -->',
                     '<!-- baloot-packet:v1 {"task":"T-1","expected_files":[[]]} -->'):
            with self.subTest(body=body):
                with self.assertRaises(self.proposed.ClaimParseError):
                    self.proposed.expected_files(body)

    def run_scan(self, body, query_path, self_task=None):
        now = datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")
        comment = {"id": 987654321, "created_at": now, "updated_at": now, "body": body}
        self.proposed.tracker_comments = lambda _reader, since=None: [comment]
        args = ["overlapcheck.py"]
        if self_task:
            args.extend(["--self-task", self_task])
        args.append(query_path)
        output = StringIO()
        try:
            with patch.object(sys, "argv", args), \
                    patch.object(self.proposed, "gh", return_value="[]"), \
                    redirect_stdout(output):
                self.proposed.main()
            return 0, output.getvalue()
        except SystemExit as exc:
            return exc.code, output.getvalue()

    def test_applied_patch_scan_loop_claims_packets_and_self_excludes_by_marker_task(self):
        from post_packet import render_comment
        packet = {"TASK_CODE": "T-1", "STATUS": "READY-NOW", "ISSUE": 1527,
                  "EXPECTED_FILES": ["src/owned"], "SAFETY_CHECK": "checked", "README_IMPACT": "none"}
        body = render_comment(packet)
        code, output = self.run_scan(body, "src/owned")
        self.assertEqual(code, 3)
        self.assertIn("CONFLICT src/owned  <-  packet comment 987654321", output)
        code, output = self.run_scan(body, "src/owned", self_task="T-1")
        self.assertEqual(code, 0)
        self.assertIn("SELF packet comment 987654321", output)

    def test_applied_patch_scan_loop_skips_decisions_and_blocks_bad_new_markers(self):
        decision = "<!-- baloot-decision:v1 -->\n## Decision — D-1\n\nRecorded."
        code, output = self.run_scan(decision, "src/owned")
        self.assertEqual(code, 0)
        self.assertIn("RESULT: CLEAR", output)
        malformed = ('<!-- baloot-packet:v1 not-json -->\n## READY-NOW — T-1\n'
                     'EXPECTED_FILES: ["src/owned"]')
        code, output = self.run_scan(malformed, "src/owned")
        self.assertEqual(code, 3)
        self.assertIn("UNPARSEABLE", output)
        mixed = ('<!-- baloot-decision:v1 -->\n'
                 '<!-- baloot-packet:v1 {"task":"T-1","expected_files":["src/owned"]} -->')
        code, output = self.run_scan(mixed, "src/owned")
        self.assertEqual(code, 3)
        self.assertIn("UNPARSEABLE", output)

    def test_applied_patch_scan_loop_keeps_unmarked_legacy_blocking(self):
        legacy = ('TASK_CODE: T-1\nSTATUS: ADMITTED\n'
                  'EXPECTED_FILES: prose says src/owned but has no exact declaration')
        code, output = self.run_scan(legacy, "src/owned")
        self.assertEqual(code, 3)
        self.assertIn("UNPARSEABLE", output)


if __name__ == "__main__":
    unittest.main()
