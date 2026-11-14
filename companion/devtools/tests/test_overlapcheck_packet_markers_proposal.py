import importlib.util
import json
import sys
import unittest
from pathlib import Path


DEVTOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEVTOOLS))
import overlapcheck
spec = importlib.util.spec_from_file_location(
    "overlapcheck_packet_markers_proposal", DEVTOOLS / "overlapcheck_packet_markers_proposal.py")
proposal = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = proposal
spec.loader.exec_module(proposal)


class MarkerProposalTests(unittest.TestCase):
    def test_decision_marker_suppresses_legacy_expected_files(self):
        body = "<!-- baloot-decision:v1 -->\n\nThe supervisor recorded a decision."
        self.assertEqual(proposal.claim_paths(body), set())
        fenced = body + '\n```text\nEXPECTED_FILES: ["src/example"]\n```'
        self.assertEqual(proposal.claim_paths(fenced), set())
        ownership = ('<!-- baloot-decision:v1 -->\nTASK_CODE: T-1\n'
                     'EXPECTED_FILES: ["scripts/decision-target"]')
        with self.assertRaisesRegex(proposal.ClaimParseError, "cannot suppress an ownership declaration"):
            proposal.claim_paths(ownership)

    def test_mixed_decision_and_packet_markers_fail_closed(self):
        body = ('<!-- baloot-decision:v1 -->\n'
                '<!-- baloot-packet:v1 {"task":"T-1","expected_files":["src/a"]} -->')
        with self.assertRaisesRegex(proposal.ClaimParseError, "cannot carry decision and packet"):
            proposal.claim_paths(body)

    def test_packet_marker_uses_marker_json_only(self):
        body = ('<!-- baloot-packet:v1 {"task":"T-1","expected_files":["src/extensionless"]} -->\n'
                'EXPECTED_FILES: ["src/forged"]')
        self.assertEqual(proposal.claim_paths(body), {"src/extensionless"})
        self.assertEqual(proposal.marker_task_code(body), "T-1")

    def test_packet_marker_claim_is_independent_of_prose_classification(self):
        body = '<!-- baloot-packet:v1 {"task":"T-2","expected_files":["src/owned"]} -->\n'
        self.assertEqual(proposal.claim_paths(body), {"src/owned"})
        self.assertEqual(proposal.marker_task_code(body), "T-2")

    def test_unmarked_legacy_keeps_current_parser_behavior(self):
        body = 'TASK_CODE: T-1\nSTATUS: ADMITTED\nEXPECTED_FILES: ["src/old"]'
        self.assertEqual(proposal.claim_paths(body), proposal.legacy_claim_paths(body))
        self.assertEqual(proposal.claim_paths(body), {"src/old"})

    def test_bad_marker_json_fails_closed_without_legacy_fallback(self):
        body = '<!-- baloot-packet:v1 {bad json} -->\nEXPECTED_FILES: ["src/fallback"]'
        with self.assertRaisesRegex(proposal.ClaimParseError, "invalid packet marker JSON"):
            proposal.claim_paths(body)

    def test_malformed_marker_paths_fail_with_claim_parse_error(self):
        for expected_files in ([1], [[]]):
            body = "<!-- baloot-packet:v1 " + json.dumps({
                "task": "T-1", "expected_files": expected_files,
            }) + " -->\nEXPECTED_FILES: [\"src/fallback\"]"
            with self.subTest(expected_files=expected_files):
                with self.assertRaises(proposal.ClaimParseError):
                    proposal.claim_paths(body)

    def test_malformed_envelope_and_nested_json_fail_closed(self):
        for marker in ("<!-- baloot-packet:v1 not-json -->",
                       "<!-- baloot-packet:v1 {\"task\":\"T\",\"expected_files\":" + "[" * 1500 + "} -->",
                       '<!-- baloot-packet:v1 {"task":"T","expected_files":["a"],"x":' + "1" * 5000 + '} -->'):
            with self.subTest(marker=marker[:40]):
                with self.assertRaises(proposal.ClaimParseError):
                    proposal.claim_paths(marker + '\nEXPECTED_FILES: ["src/fallback"]')

    def test_marker_examples_in_fences_and_blockquotes_are_ignored(self):
        bodies = [
            'TASK_CODE: T-1\nSTATUS: READY-NOW\nEXPECTED_FILES: ["src/legacy"]\n'
            '```\n<!-- baloot-decision:v1 -->\n```',
            'TASK_CODE: T-1\nSTATUS: READY-NOW\nEXPECTED_FILES: ["src/legacy"]\n'
            '> <!-- baloot-decision:v1 -->',
        ]
        for body in bodies:
            with self.subTest(body=body):
                self.assertIsNone(proposal.marker_claim(body))
                self.assertEqual(proposal.claim_paths(body), {"src/legacy"})

    def test_decision_marker_in_code_fence_does_not_suppress_packet_marker(self):
        body = ('<!-- baloot-packet:v1 {"task":"T-3","expected_files":["src/owned"]} -->\n'
                '```\n<!-- baloot-decision:v1 -->\n```')
        self.assertEqual(proposal.marker_claim(body)[0], "packet")
        self.assertEqual(proposal.claim_paths(body), {"src/owned"})

    def test_all_six_incident_comments_have_explicit_correct_role(self):
        fixture = DEVTOOLS / "tests/fixtures/issue-1527-marker-incident-comments.json"
        incidents = json.loads(fixture.read_text(encoding="utf-8"))
        expected_roles = {
            6679190641: "packet-only",
            6680790016: "decision-only",
            6680862859: "decision-only",
            6681616278: "decision-plus-split-task-packets",
            6681886388: "packet-only",
            6682251192: "decision-plus-task-packet",
        }
        self.assertEqual({row["id"]: row["treatment"] for row in incidents}, expected_roles)
        expected_packets = {
            6679190641: [("fix-pr1669-auto-826c1463", {
                "scripts/ci-execution-plan.json", "scripts/ci-execution-plan.test.mjs"})],
            6680790016: [],
            6680862859: [],
            6681616278: [
                ("B029-1", {
                    "apps/api/prisma/rules-publication.prisma",
                    "apps/api/prisma/migrations/20261031170000_rules_publication/migration.sql",
                    "apps/api/src/game/rules-publication/rules-publication-prisma.ts",
                    "apps/api/src/game/rules-publication/rules-publication-prisma.real-postgres.spec.ts",
                    "apps/api/src/game/module.json", "apps/api/src/game/AGENTS.md",
                    ".github/workflows/stab-001a-real-postgres-ci.yml",
                    "scripts/ci-parity-stab-storage.sh", "scripts/ci-parity.sh",
                }),
                ("B029-1B", {
                    "scripts/ci-parity-report-gates.workflow-coverage.mjs",
                    "scripts/ci-parity-report-gates.stab-publication.test.mjs",
                }),
            ],
            6681886388: [("BACKUP-KEY-BOOTSTRAP", {
                "ops/backup/Dockerfile", "scripts/ops/verify-backup-cron-image.mjs",
                "scripts/ops/backup-cron-image.test.mjs"})],
            6682251192: [("s-budget", {
                "scripts/verify-file-size-budget.mjs", "scripts/verify-file-size-budget.test.mjs",
                "scripts/file-size-budget.baseline.json"})],
        }
        for incident in incidents:
            comment_id = incident["id"]
            with self.subTest(comment_id=comment_id):
                source = incident["body"]
                self.assertTrue(source)
                expected = expected_packets[comment_id]
                self.assertEqual([(p["task"], set(p["expected_files"])) for p in incident["packet_records"]], expected)
                if comment_id == 6680790016:
                    self.assertFalse(overlapcheck.packet_evidence(source))
                elif comment_id == 6680862859:
                    self.assertEqual(proposal.marker_claim(source)[0], "decision")
                    self.assertEqual(proposal.claim_paths(source), set())
                elif comment_id == 6681886388:
                    legacy_errors = []
                    for section in overlapcheck.claim_sections(source):
                        if overlapcheck.claim_kind(section)[0] == "IMPLEMENTATION":
                            try:
                                overlapcheck.expected_files(section)
                            except overlapcheck.ClaimParseError:
                                legacy_errors.append(section)
                    self.assertTrue(legacy_errors, "incident must retain its legacy parse failure in the fixture")
                else:
                    source_paths = set().union(*(overlapcheck.expected_files(section)
                                                 for section in overlapcheck.claim_sections(source)))
                    projected_paths = set().union(*(paths for _, paths in expected))
                    if comment_id == 6681616278:
                        self.assertTrue(source_paths <= projected_paths)
                    else:
                        self.assertEqual(source_paths, projected_paths)
                has_decision = incident["treatment"].startswith("decision-") or incident["treatment"] == "decision-only"
                if has_decision:
                    decision_body = "<!-- baloot-decision:v1 -->\n" + source
                    if expected:
                        with self.assertRaises(proposal.ClaimParseError):
                            proposal.claim_paths(decision_body)
                    else:
                        self.assertEqual(proposal.claim_paths(decision_body), set())
                        self.assertEqual(proposal.marker_claim(decision_body)[0], "decision")
                for packet in expected:
                    task, paths = packet
                    self.assertTrue(all(path in source for path in paths),
                                    f"comment {comment_id} does not contain all recorded paths")
                    marker = {"task": task, "expected_files": sorted(paths)}
                    body = ("<!-- baloot-packet:v1 " + json.dumps(marker, separators=(",", ":"))
                            + " -->\n## READY-NOW\nEXPECTED_FILES: " + json.dumps(sorted(paths)))
                    self.assertEqual(proposal.claim_paths(body), paths)
                    self.assertEqual(proposal.marker_task_code(body), task)


if __name__ == "__main__":
    unittest.main()
