"""Ownership declarations, including the real prerequisite/analysis regressions."""
import unittest

from tests.test_overlapcheck import FILE, checker, comment, fixture, observe, packet, pull

PRIVACY = (
    "scripts/mobile-reconnect-resync-privacy-scope.mjs",
    "scripts/verify-mobile-reconnect-resync-privacy-runtime.test.mjs",
    "scripts/verify-mobile-reconnect-resync-privacy-runtime.mjs",
)
POLICY = "scripts/verifiers/ast-core/import-allowlist.json"


class DeclarationTests(unittest.TestCase):
    def test_exact_path_accepts_extensionless_repository_files(self):
        for path in ("ops/backup/Dockerfile", "Makefile", ".github/CODEOWNERS"):
            with self.subTest(path=path):
                self.assertEqual(checker.exact_path(path), path)

    def test_exact_path_keeps_next_route_brackets_as_literal_path_parts(self):
        path = "apps/[id]/page.tsx"
        self.assertEqual(checker.exact_path(path), path)

    def test_exact_path_rejects_noncanonical_or_glob_paths(self):
        for path in ("/abs/path", "a/../b", "a//b", "*.md", "a?.md", "a\\b", "a\x00b", "a\n"):
            with self.subTest(path=path):
                with self.assertRaises(checker.ClaimParseError):
                    checker.exact_path(path)

    def test_recorded_prerequisite_references_do_not_claim_privacy_paths(self):
        for identifier in (6562920386, 6562528062, 6561900520):
            with self.subTest(comment=identifier):
                code, output, _, _ = observe([fixture(f"c{identifier}.json")], paths=PRIVACY)
                self.assertEqual(code, 0, output)
                self.assertNotIn("CONFLICT", output)

    def test_recorded_prefixed_empty_analysis_scope_is_not_implementation(self):
        code, output, _, calls = observe([fixture("c6561495567.json")], paths=[POLICY])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)
        self.assertFalse(any("state=closed" in call for call in calls))

    def test_recorded_blocker_report_does_not_own_paths_in_its_command_or_diagnosis(self):
        c = fixture("c6562008602.json")
        self.assertEqual(observe([c], paths=[POLICY])[0], 0)

    def test_audit_prerequisite_label_bounds_an_exact_path_table(self):
        for label in ("ADDITIONAL AUDIT PREREQUISITE:", "**ADDITIONAL AUDIT PREREQUISITE**"):
            with self.subTest(label=label):
                extra = f"\n\n{label}\n\n| Exact path | Reason |\n|---|---|\n| `{PRIVACY[0]}` | Separate |"
                self.assertEqual(observe([packet("STATUS: ADMITTED", extra)], paths=PRIVACY)[0], 0)

    def test_packet_status_controls_future_implementation_table(self):
        c = fixture("c6561495567.json")
        c["body"] = c["body"].replace(
            "STATUS: PACKET_READY / WAITING_FOR_CLAUDE_AGREEMENT.", "STATUS: ADMITTED."
        )
        code, output, _, _ = observe([c], paths=[POLICY])
        self.assertEqual(code, 3, output)
        self.assertIn("CONFLICT " + POLICY, output)

    def test_auth_packet_exact_table_still_claims_its_own_paths_when_admitted(self):
        c = fixture("c6562528062.json")
        c["body"] = c["body"].replace("STATUS: CONDITIONAL / HELD", "STATUS: ADMITTED")
        path = "apps/api/src/db/private-delivery-deletion.ts"
        code, output, _, _ = observe([c], paths=[path])
        self.assertEqual(code, 3, output)
        self.assertIn("CONFLICT " + path, output)
        self.assertEqual(observe([c], paths=PRIVACY)[0], 0)

    def test_only_declared_files_are_owned_by_admitted_packet(self):
        extra = (
            f"\nRequired commands: `node --test {PRIVACY[1]}`.\n"
            f"They are NOT EXPECTED_FILES: `{PRIVACY[0]}`.\n"
            f"Dependency/prerequisite: `{PRIVACY[2]}`.\n"
            f"\n## ADDITIONAL AUDIT PREREQUISITE\n\n"
            f"| Exact path | Reason |\n|---|---|\n| `{PRIVACY[0]}` | Separate task |\n"
        )
        c = packet("STATUS: ADMITTED", extra)
        self.assertEqual(observe([c], paths=PRIVACY)[0], 0)
        self.assertEqual(observe([c])[0], 3)

    def test_exact_path_tables_claim_only_the_path_column(self):
        for heading in ("EXPECTED_FILES", "Proposed future implementation EXPECTED_FILES", "Exact paths"):
            body = (
                f"TASK_CODE: TASK-1\nSTATUS: AGREED implementation\n\n## {heading}\n\n"
                f"| Exact repository path | Reason |\n|---|---|\n"
                f"| `{FILE}` | Calls `{PRIVACY[0]}` and runs `{PRIVACY[1]}` |\n"
            )
            with self.subTest(heading=heading):
                self.assertEqual(observe([comment(body)])[0], 3)
                self.assertEqual(observe([comment(body)], paths=PRIVACY)[0], 0)

    def test_exact_path_column_can_follow_a_reason_column(self):
        body = (
            "STATUS: ADMITTED\n\n## EXPECTED_FILES\n\n"
            f"| Reason | Exact path |\n|---|---|\n| Uses `{PRIVACY[0]}` | `{FILE}` |\n"
        )
        self.assertEqual(observe([comment(body)])[0], 3)
        self.assertEqual(observe([comment(body)], paths=PRIVACY)[0], 0)

    def test_ambiguous_table_and_incomplete_unknown_scope_fail_closed(self):
        declarations = (
            "EXPECTED_FILES:",
            "EXPECTED_FILES:\n\n| Path | Exact path |\n|---|---|\n| `scripts/a.mjs` | `scripts/b.mjs` |",
        )
        for declaration in declarations:
            with self.subTest(declaration=declaration):
                code, output, _, _ = observe([comment("STATUS: UNKNOWN\n" + declaration)])
                self.assertEqual(code, 3, output)
                self.assertIn("UNPARSEABLE", output)

    def test_inline_list_table_and_json_declarations_preserve_real_claims(self):
        declarations = (
            f"EXPECTED_FILES: `{FILE}`, `{PRIVACY[0]}`",
            f'EXPECTED_FILES: ["{FILE}", "{PRIVACY[0]}"]',
            f"EXPECTED_FILES:\n- `{FILE}` — uses `{PRIVACY[1]}`\n- `{PRIVACY[0]}`",
            f"EXPECTED_FILES:\n\n| Path | Cap |\n|---|---|\n| `{FILE}` | 600 |\n| `{PRIVACY[0]}` | 600 |",
        )
        for declaration in declarations:
            with self.subTest(declaration=declaration):
                c = comment(f"TASK_CODE: TASK-1\nSTATUS: ADMITTED\n{declaration}")
                for path in (FILE, PRIVACY[0]):
                    self.assertEqual(observe([c], paths=[path])[0], 3)
                self.assertEqual(observe([c], paths=[PRIVACY[1]])[0], 0)

    def test_plain_path_list_ends_before_metadata_and_other_lists(self):
        body = (
            "# Task packet: fix-something-test\n\nSTATUS: ADMITTED\nEXPECTED_FILES now exactly:\n"
            f"- {FILE} (current 100)\n- {PRIVACY[0]} ONLY (cap 600)\n"
            f"SERENA: used; required test `{PRIVACY[1]}`\n\n"
            "Unchanged test requirements:\n- Run all related commands.\n"
        )
        self.assertEqual(observe([comment(body)])[0], 3)
        self.assertEqual(observe([comment(body)], paths=[PRIVACY[0]])[0], 3)
        self.assertEqual(observe([comment(body)], paths=[PRIVACY[1]])[0], 0)

    def test_colon_reasons_and_semicolon_declarations_claim_every_entry(self):
        body = (
            f"STATUS: ADMITTED\nEXPECTED_FILES: `{FILE}`: first reason; "
            f"`{PRIVACY[0]}` — second reason.\n\n"
            "| Attempt | Exact injected load |\n|---|---|\n| Control | 0 workers |\n"
        )
        for path in (FILE, PRIVACY[0]):
            self.assertEqual(observe([comment(body)], paths=[path])[0], 3)
        self.assertEqual(observe([comment(body)], paths=[PRIVACY[1]])[0], 0)

    def test_unknown_status_with_declared_empty_analysis_scope_remains_analysis(self):
        c = packet("STATUS: PARTIAL ROOT CAUSE ESTABLISHED", "EXPECTED_FILES NOW: []")
        code, output, _, _ = observe([c])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)

    def test_read_only_result_heading_does_not_make_an_implementation_claim(self):
        c = comment(f"## diag-example — read-only result\n\nEXPECTED_FILES for this diagnostic: `[]`. Inspected `{FILE}`.")
        code, output, _, _ = observe([c])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)

    def test_implementation_mention_does_not_admit_analysis_status(self):
        for status in ("PACKET_READY", "NOT READY", "PACKET-ONLY", "READ-ONLY", "ANALYSIS ONLY", "SCOPE_REQUEST", "WAITING_FOR_CLAUDE_AGREEMENT"):
            with self.subTest(status=status):
                c = packet(f"STATUS: {status}", "\n## Dependency\n\nSTATUS: ADMITTED\n")
                self.assertEqual(observe([c])[0], 0)

    def test_agreed_tasks_with_same_path_conflict_with_either_self_task(self):
        cs = [packet("STATUS: AGREED implementation", task="IMPL-A"), packet("STATUS: ADMITTED", task="IMPL-B")]
        for task in ("IMPL-A", "IMPL-B"):
            code, output, _, _ = observe(cs, flags=["--self-task", task])
            self.assertEqual(code, 3, output)
            self.assertIn("CONFLICT " + FILE, output)

    def test_unknown_status_does_not_default_to_implementation_or_clear(self):
        c = packet("STATUS: SOMETHING_NEW")
        self.assertEqual(checker.claim_kind(c["body"])[0], "UNCLASSIFIED")
        code, output, _, _ = observe([c])
        self.assertEqual(code, 3, output)
        self.assertIn("UNCLASSIFIED", output)
        self.assertNotIn("RESULT: CLEAR", output)

    def test_unknown_packet_header_without_scope_fails_closed(self):
        code, output, _, _ = observe([comment("STATUS: UNKNOWN\nWaiting for scope.")])
        self.assertEqual(code, 3, output)
        self.assertIn("UNPARSEABLE", output)

    def test_unparseable_declaration_fails_closed_even_without_a_path_match(self):
        for declaration in (
            "EXPECTED_FILES: ask the supervisor",
            "EXPECTED_FILES: [\"scripts/unclosed.mjs\"",
            "EXPECTED_FILES:\n- /abs/path",
            "EXPECTED_FILES:\n\n| Path | Reason |\n|---|---|\n| /abs/path | Awaiting scope |",
            "EXPECTED_FILES: `scripts/a.mjs`, ???",
            "EXPECTED_FILES: `scripts/*.mjs`",
            "EXPECTED_FILES: `../outside.mjs`",
            'EXPECTED_FILES: ["scripts/a.mjs"], ???',
            'EXPECTED_FILES: ["scripts/a.mjs"] ???',
            "EXPECTED_FILES:",
        ):
            with self.subTest(declaration=declaration):
                c = comment(f"TASK_CODE: TASK-1\nSTATUS: ADMITTED\n{declaration}")
                code, output, _, _ = observe([c])
                self.assertEqual(code, 3, output)
                self.assertIn("UNPARSEABLE", output)
                self.assertNotIn("RESULT: CLEAR", output)

    def test_missing_declaration_in_admitted_packet_is_unparseable(self):
        code, output, _, _ = observe([comment("TASK_CODE: TASK-1\nSTATUS: ADMITTED\nRequired tests only.")])
        self.assertEqual(code, 3, output)
        self.assertIn("UNPARSEABLE", output)

    def test_fenced_and_quoted_examples_cannot_add_claims_or_change_status(self):
        decoys = (
            f"\n\n```text\nSTATUS: NOT READY\nEXPECTED_FILES: `{PRIVACY[0]}`\n```",
            f"\n\n> STATUS: NOT READY\n> EXPECTED_FILES: `{PRIVACY[0]}`",
        )
        for decoy in decoys:
            with self.subTest(decoy=decoy):
                c = packet("STATUS: ADMITTED", decoy)
                self.assertEqual(observe([c])[0], 3)
                self.assertEqual(observe([c], paths=PRIVACY)[0], 0)

    def test_open_pr_overlap_remains_independent_of_parsed_packet_scope(self):
        cs = [fixture("c6561495567.json")]
        code, output, _, _ = observe(cs, prs=[pull()], files={12: [{"filename": POLICY}]}, paths=[POLICY])
        self.assertEqual(code, 3, output)
        self.assertIn("open PR #12", output)


if __name__ == "__main__":
    unittest.main()
