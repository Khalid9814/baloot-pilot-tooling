"""Policy regressions; all GitHub observations are deterministic REST fixtures."""
import contextlib
import importlib.util
from importlib.machinery import SourceFileLoader
import io
import json
import os
import subprocess
import tempfile
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

SOURCE = Path(os.environ.get("OVERLAPCHECK_SOURCE", str(Path(__file__).parents[1] / "overlapcheck.py")))
FIXTURES = Path(__file__).with_name("fixtures") / "overlapcheck"
NOW = datetime(2026, 11, 1, 13, 55, tzinfo=timezone.utc).timestamp()
FILE = "apps/api/src/game/phases/play.handler.ts"
RECORDED = {
    6558311328: "apps/api/src/game/start/state.ts",
    6558616603: "scripts/verifiers/authoritative-room-action-inventory.mjs",
    6558307339: "packages/game-protocol/src/payloads.ts",
    6558059651: FILE,
    6557223501: "scripts/verify-mobile-reconnect-resync-privacy-runtime.mjs",
}


def load_checker(source=SOURCE):
    # The two local tool directories both have a common.py. Isolate their imports
    # without changing any other suite's modules or the production import contract.
    with patch.dict(sys.modules), patch.object(sys, "path", list(sys.path)):
        for name in ("common", "tracker"):
            sys.modules.pop(name, None)
        spec = importlib.util.spec_from_loader("overlap_claims_under_test", SourceFileLoader("overlap_claims_under_test", str(source)))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module


checker = load_checker()


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def comment(body, identifier=100, created_at="2026-11-01T13:00:00Z"):
    return {"id": identifier, "body": body, "created_at": created_at, "user": {"login": "owner"}}


def packet(declaration="STATUS: READY-NOW", extra="", task="TASK-1"):
    return comment(f"TASK_CODE: {task}\n{declaration}\nEXPECTED_FILES: `{FILE}`\n{extra}", identifier=sum(map(ord, task)))


def pull(number=12, state="open", task="TASK-1", merged_at=None):
    return {
        "number": number, "title": f"{task}: bounded implementation", "state": state,
        "body": f"TASK_CODE: {task}", "head": {"ref": f"codex/{task.lower()}", "repo": {"full_name": "Khalid9814/baloot-platform"}},
        "merged_at": merged_at, "updated_at": "2026-11-01T13:30:00Z",
    }


def observe(comments=(), prs=(), files=None, closed=(), branches=None, flags=(), paths=(FILE,), archive=()):
    calls = []
    files = files or {}
    branches = branches or {}
    all_prs = {pr["number"]: pr for pr in [*prs, *closed]}

    def api(endpoint, paginate=True, **kwargs):
        calls.append(endpoint)
        url = urlsplit(endpoint)
        query = parse_qs(url.query)
        if url.path.endswith("/pulls"):
            rows = prs if query.get("state") == ["open"] else closed
            page = int(query.get("page", ["1"])[0])
            return json.dumps(list(rows)[(page - 1) * 100:page * 100])
        if "/pulls/" in url.path:
            number = int(url.path.split("/pulls/")[1].split("/")[0])
            return json.dumps(files.get(number, []) if url.path.endswith("/files") else all_prs[number])
        if "/branches/" in url.path:
            from urllib.parse import unquote
            name = unquote(url.path.split("/branches/")[1])
            return json.dumps(branches.get(name))
        if "/issues/1527/comments" in url.path:
            return json.dumps(list(comments))
        if "/issues/929/comments" in url.path:
            return json.dumps(list(archive))
        raise AssertionError(f"unexpected REST endpoint: {endpoint}")

    output, errors = io.StringIO(), io.StringIO()
    with patch.object(checker, "gh", side_effect=api), patch.object(checker.time, "time", return_value=NOW), \
            patch.object(sys, "argv", [str(SOURCE), *flags, *paths]), \
            contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        try:
            checker.main()
            code = 0
        except SystemExit as exc:
            code = exc.code
    return code, output.getvalue(), errors.getvalue(), calls


class OverlapClaimTests(unittest.TestCase):
    def test_recorded_false_positives_are_info_and_clear(self):
        for identifier, path in RECORDED.items():
            with self.subTest(comment=identifier):
                code, output, _, _ = observe(
                    [fixture(f"c{identifier}.json")], paths=[path], closed=[fixture("pr1552.json")],
                )
                self.assertEqual(code, 0, output)
                self.assertIn("INFO", output)
                self.assertIn(str(identifier), output)
                self.assertIn("EXPIRED: merged PR #1552" if identifier == 6557223501 else "ANALYSIS-ONLY", output)
                self.assertNotIn("CONFLICT", output)
                self.assertIn("RESULT: CLEAR", output)

    def test_analysis_declarations_are_case_insensitive(self):
        for marker in ("READ-ONLY", "read only", "PACKET-ONLY", "packet only", "NOT READY", "DESIGN ONLY"):
            with self.subTest(marker=marker):
                code, output, _, calls = observe([packet(f"KIND: {marker}")])
                self.assertEqual(code, 0, output)
                self.assertIn("ANALYSIS-ONLY", output)
                self.assertFalse(any("state=closed" in call for call in calls))

    def test_empty_current_scope_is_analysis(self):
        for marker in ("EXPECTED_FILES NOW: []", "EXPECTED_FILES: `[]`", "No implementation admission"):
            with self.subTest(marker=marker):
                code, output, _, _ = observe([packet(marker)])
                self.assertEqual(code, 0, output)
                self.assertIn("INFO", output)

    def test_ready_now_overrides_every_analysis_marker(self):
        for marker in ("READ-ONLY", "PACKET-ONLY", "NOT READY", "DESIGN ONLY", "EXPECTED_FILES NOW: []", "No implementation admission"):
            with self.subTest(marker=marker):
                code, output, _, _ = observe([packet("STATUS: READY-NOW", marker)])
                self.assertEqual(code, 3, output)
                self.assertIn("CONFLICT", output)

    def test_admitted_implementation_overrides_analysis(self):
        for marker in ("STATUS: ADMITTED", "IMPLEMENTATION_ADMISSION: APPROVED", "Admitted packet", "Implementation admitted",
                       "KIND: admitted implementation", "PACKET: ADMITTED", "IMPLEMENTATION: ADMITTED", "SCOPE: APPROVED"):
            with self.subTest(marker=marker):
                code, output, _, _ = observe([packet(marker, "KIND: READ-ONLY\nEXPECTED_FILES NOW: []")])
                self.assertEqual(code, 3, output)

    def test_negated_readiness_or_admission_is_not_positive(self):
        for marker in ("STATUS: NOT READY-NOW", "No admitted packet; KIND: PACKET-ONLY", "Implementation not admitted; KIND: DESIGN ONLY"):
            with self.subTest(marker=marker):
                code, output, _, _ = observe([packet(marker)])
                self.assertEqual(code, 0, output)

    def test_legacy_packets_remain_conservative_claims(self):
        self.assertEqual(observe([packet("")])[0], 3)

    def test_read_only_dependency_is_not_a_declaration(self):
        self.assertEqual(observe([packet("", "Keep the read-only dependency unchanged.")])[0], 3)

    def test_open_pr_files_conflict_even_when_its_packet_is_analysis(self):
        code, output, _, _ = observe(
            [packet("STATUS: NOT READY")], [pull()], {12: [{"filename": FILE}]},
        )
        self.assertEqual(code, 3, output)
        self.assertIn("open PR #12", output)
        self.assertIn("INFO", output)

    def test_open_pr_file_without_any_packet_still_conflicts(self):
        self.assertEqual(observe(prs=[pull()], files={12: [{"filename": FILE}]})[0], 3)

    def test_active_scope_approval_conflicts(self):
        approval = fixture("c6557223501.json")
        path = RECORDED[6557223501]
        code, output, _, _ = observe([approval], paths=[path])
        self.assertEqual(code, 3, output)

    def test_mixed_dispositions_do_not_retire_another_active_task(self):
        c = fixture("c6557223501.json")
        c["body"] += f"\n3) TASK-2 scope request: APPROVED, bounded. EXPECTED_FILES: `{FILE}`\n"
        code, output, _, _ = observe([c], closed=[fixture("pr1552.json")])
        self.assertEqual(code, 3, output)

    def test_merged_task_expires_only_its_own_claim(self):
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        code, output, _, _ = observe(
            [packet()], closed=[done], branches={"codex/task-1": {"name": "codex/task-1"}},
        )
        self.assertEqual(code, 0, output)
        self.assertIn("EXPIRED", output)
        self.assertIn("#12", output)
        self.assertEqual(observe([packet(task="TASK-2")], closed=[done])[0], 3)

    def test_historical_merged_reference_is_not_task_completion(self):
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z", task="OTHER-1")
        self.assertEqual(observe([packet(extra="Depends on merged PR #12")], closed=[done])[0], 3)

    def test_completion_before_fresh_claim_does_not_expire_it(self):
        done = pull(state="closed", merged_at="2026-11-01T12:00:00Z")
        self.assertEqual(observe([packet()], closed=[done])[0], 3)

    def test_open_successor_keeps_a_task_claim_live(self):
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        self.assertEqual(observe([packet()], prs=[pull(number=13)], closed=[done])[0], 3)

    def test_unmerged_closed_pr_with_live_branch_is_not_completion(self):
        pr = pull(state="closed")
        self.assertEqual(observe([packet()], closed=[pr], branches={"codex/task-1": {"name": "codex/task-1"}})[0], 3)

    def test_explicit_merged_pr_expires_claim_without_task_name(self):
        pr = pull(state="closed", task="OTHER-1", merged_at="2026-11-01T13:15:00Z")
        code, output, _, _ = observe([packet(extra="PR: #12")], closed=[pr])
        self.assertEqual(code, 0, output)
        self.assertIn("#12", output)

    def test_branch_absence_expires_but_existing_branch_preserves_claim(self):
        c = packet(extra="WORK_BRANCH: codex/active-task\nHEAD: " + "a" * 40)
        code, output, _, _ = observe([c])
        self.assertEqual(code, 0, output)
        self.assertIn("branch gone", output)
        self.assertEqual(observe([c], branches={"codex/active-task": {"name": "codex/active-task"}})[0], 3)

    def test_proposed_branch_absence_does_not_retire_ready_packet(self):
        c = packet(extra="WORK_BRANCH: codex/future-task (proposed; not created)")
        self.assertEqual(observe([c])[0], 3)

    def test_self_task_is_repeatable_and_does_not_skip_other_pr_files(self):
        own = [packet(task="TASK-1"), packet(task="TASK-2")]
        flags = ["--self-task", "TASK-1", "--self-task", "TASK-2"]
        self.assertEqual(observe(own, flags=flags)[0], 0)
        self.assertEqual(observe(own, [pull()], {12: [{"filename": FILE}]}, flags=flags)[0], 3)
        self.assertEqual(observe([*own, packet(task="TASK-3")], flags=flags)[0], 3)

    def test_repeated_self_pr_excludes_each_requested_pr(self):
        files = {12: [{"filename": FILE}], 13: [{"filename": FILE}], 14: [{"filename": FILE}]}
        both = ["--self-pr", "12", "--self-pr", "13"]
        self.assertEqual(observe(prs=[pull(), pull(13)], files=files, flags=both)[0], 0)
        self.assertEqual(observe(prs=[pull(), pull(13), pull(14)], files=files, flags=both)[0], 3)

    def test_self_pr_only_excludes_requested_pr(self):
        files = {12: [{"filename": FILE}], 13: [{"filename": FILE}]}
        self.assertEqual(observe(prs=[pull()], files=files, flags=["--self-pr", "12"])[0], 0)
        self.assertEqual(observe(prs=[pull(), pull(13)], files=files, flags=["--self-pr", "12"])[0], 3)

    def test_older_packets_and_serial_files_keep_warn_semantics(self):
        old = packet()
        old["created_at"] = "2026-11-01T09:00:00Z"
        code, output, _, _ = observe([old])
        self.assertEqual(code, 0, output)
        self.assertIn("WARN", output)
        serial = "apps/api/src/game/AGENTS.md"
        code, output, _, _ = observe([comment(f"TASK_CODE: TASK-1\nEXPECTED_FILES: `{serial}`")], paths=[serial])
        self.assertEqual(code, 0, output)
        self.assertIn("WARN", output)

    def test_archive_tracker_still_participates(self):
        self.assertEqual(observe(archive=[packet()])[0], 3)

    def test_only_confirmed_404_is_branch_absence(self):
        for status, expected in ((404, "null"), (403, None), (500, None)):
            response = subprocess.CompletedProcess([], 1, "", f"gh: unavailable (HTTP {status})")
            with self.subTest(status=status), patch.object(checker.subprocess, "run", return_value=response), \
                    contextlib.redirect_stderr(io.StringIO()):
                if expected:
                    self.assertEqual(checker.gh("repos/example/repo/branches/a", allow_missing=True), expected)
                else:
                    with self.assertRaises(SystemExit) as raised:
                        checker.gh("repos/example/repo/branches/a", allow_missing=True)
                    self.assertEqual(raised.exception.code, 2)


    def test_standalone_analysis_declaration_is_printed_even_without_packet_fields(self):
        c = comment(f"READ-ONLY\nInspected `{FILE}`")
        code, output, _, _ = observe([c])
        self.assertEqual(code, 0, output)
        self.assertIn("INFO", output)

    def test_standalone_admission_is_not_filtered_out(self):
        c = comment(f"KIND: admitted implementation\n`{FILE}`\nEXPECTED_FILES NOW: []")
        self.assertEqual(observe([c])[0], 3)

    def test_approval_in_principle_does_not_admit_implementation(self):
        body = f"1) TASK-1 scope request: APPROVED IN PRINCIPLE only. It is not implementation-ready. EXPECTED_FILES: `{FILE}`"
        code, output, _, _ = observe([comment(body)])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)

    def test_prospective_admission_does_not_override_current_analysis(self):
        for future in ("After the final packet is admitted, run tests.", "Re-evaluate if the final admitted implementation changes scope."):
            with self.subTest(future=future):
                self.assertEqual(observe([packet("STATUS: NOT READY", future)])[0], 0)

    def test_unicode_dashes_and_markdown_declarations(self):
        for marker in ("**KIND: READ‑ONLY**", "STATUS: **PACKET—ONLY**", "KIND: DESIGN-ONLY"):
            with self.subTest(marker=marker):
                self.assertEqual(observe([packet(marker)])[0], 0)

    def test_an_existing_current_branch_prevents_expiry_by_an_old_deleted_branch(self):
        done = pull(state="closed")
        c = packet(extra="WORK_BRANCH: codex/current-branch")
        branches = {"codex/current-branch": {"name": "codex/current-branch"}}
        self.assertEqual(observe([c], closed=[done], branches=branches)[0], 3)

    def test_numbered_dependency_in_pr_body_does_not_own_its_task(self):
        done = pull(state="closed", task="OTHER-1", merged_at="2026-11-01T13:15:00Z")
        done["body"] += "\n1) TASK-1 dependency was inspected."
        self.assertEqual(observe([packet()], closed=[done])[0], 3)

    def test_edited_admission_after_merge_remains_a_live_claim(self):
        c = packet()
        c["updated_at"] = "2026-11-01T13:25:00Z"
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        self.assertEqual(observe([c], closed=[done])[0], 3)

    def test_closed_unmerged_pr_with_deleted_branch_is_expired(self):
        code, output, _, _ = observe([packet()], closed=[pull(state="closed")])
        self.assertEqual(code, 0, output)
        self.assertIn("EXPIRED: branch gone", output)

    def test_lifecycle_reads_are_cached_for_multiple_claims(self):
        c = packet(extra="WORK_BRANCH: codex/active-task\nHEAD: " + "a" * 40)
        other = {**c, "id": c["id"] + 1}
        _, _, _, calls = observe([c, other])
        self.assertEqual(sum("state=closed" in call for call in calls), 1)
        self.assertEqual(sum("/branches/" in call for call in calls), 1)

    def test_unrelated_self_task_does_not_exempt_analysis_or_implementation(self):
        c = packet("KIND: READ-ONLY")
        code, output, _, _ = observe([c], flags=["--self-task", "OWN-1"])
        self.assertEqual(code, 0, output)
        self.assertIn("INFO", output)
        self.assertEqual(observe([packet()], flags=["--self-task", "OWN-1"])[0], 3)

    def test_empty_or_malformed_github_observation_is_not_clear(self):
        for response in ("", "not-json"):
            with self.subTest(response=response), patch.object(checker, "gh", return_value=response), \
                    patch.object(sys, "argv", [str(SOURCE), FILE]):
                with self.assertRaises((checker.ClosedError, ValueError)):
                    checker.main()


    def test_future_ready_now_instructions_do_not_admit_blocked_packet(self):
        extra = "No READY-NOW packet was posted.\nThe finalized READY-NOW packet must give commands.\nIf exit 0, post ONE complete READY-NOW packet."
        code, output, _, _ = observe([packet("STATUS: BLOCKED; NOT READY for implementation", extra)])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)

    def test_missing_preimplementation_branch_never_retires_ready_or_admitted_packet(self):
        for marker in ("STATUS: READY-NOW", "STATUS: ADMITTED"):
            with self.subTest(marker=marker):
                self.assertEqual(observe([packet(marker, "WORK_BRANCH: codex/not-started-yet")])[0], 3)

    def test_declared_branch_identifies_attempt_even_when_task_name_is_reused(self):
        c = packet(extra="WORK_BRANCH: codex/new-attempt")
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        self.assertEqual(observe([c], closed=[done])[0], 3)

    def test_task_identifiers_without_hyphens_can_expire(self):
        done = pull(state="closed", task="API06", merged_at="2026-11-01T13:15:00Z")
        self.assertEqual(observe([packet(task="API06")], closed=[done])[0], 0)

    def test_implementation_branch_ownership_can_identify_completed_task(self):
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        done.update(title="Extract implementation helper", body="")
        done["head"]["ref"] = "codex/impl-task-1"
        self.assertEqual(observe([packet()], closed=[done])[0], 0)


    def test_live_ready_packet_with_uncreated_branch_still_conflicts(self):
        c = fixture("c6558783744.json")
        code, output, _, _ = observe([c], paths=[RECORDED[6557223501]], closed=[fixture("pr1552.json")])
        self.assertEqual(code, 3, output)
        self.assertIn("CONFLICT", output)

    def test_live_blocked_packet_with_future_ready_now_instructions_is_analysis(self):
        c = fixture("c6558307784.json")
        code, output, _, _ = observe([c], paths=[RECORDED[6557223501]])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)

    def test_closed_pr_pagination_reaches_matching_task(self):
        done = pull(state="closed", merged_at="2026-11-01T13:15:00Z")
        closed = [pull(number=n, state="closed", task=f"OTHER-{n}") for n in range(20, 120)] + [done]
        code, output, _, calls = observe([packet()], closed=closed)
        self.assertEqual(code, 0, output)
        self.assertEqual(sum("state=closed" in call for call in calls), 2)

    def test_foreign_or_deleted_head_repository_does_not_prove_branch_absence(self):
        for repo in (None, {"full_name": "other/fork"}):
            done = pull(state="closed")
            done["head"]["repo"] = repo
            with self.subTest(repo=repo):
                self.assertEqual(observe([packet()], closed=[done])[0], 3)

    def test_nullable_pr_body_is_supported(self):
        pr = pull()
        pr["body"] = None
        self.assertEqual(observe([packet()], prs=[pr])[0], 3)

    def test_malformed_branch_observation_fails_closed(self):
        c = packet(extra="WORK_BRANCH: codex/active-task\nHEAD: " + "a" * 40)
        with self.assertRaises(checker.ClosedError):
            observe([c], branches={"codex/active-task": {"name": "other-branch"}})

    def test_cli_observation_errors_and_missing_arguments_exit_two(self):
        with tempfile.TemporaryDirectory() as empty_path:
            for arguments in ([FILE], [], ["--self-task"]):
                with self.subTest(arguments=arguments):
                    result = subprocess.run(
                        [sys.executable, str(SOURCE), *arguments], capture_output=True, text=True,
                        env={**os.environ, "PATH": empty_path, "PYTHONDONTWRITEBYTECODE": "1"},
                    )
                    self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
                    self.assertNotIn("RESULT: CLEAR", result.stdout)


    def test_examples_of_empty_scope_and_no_admission_are_not_declarations(self):
        for prose in ("Documentation example: EXPECTED_FILES NOW: []", "The template says No implementation admission when blocked."):
            with self.subTest(prose=prose):
                self.assertEqual(observe([packet("", prose)])[0], 3)


    def test_historical_scope_approval_is_not_current_implementation_admission(self):
        c = packet("KIND: READ-ONLY", "Historical note: OTHER-1 scope request: APPROVED, bounded.")
        code, output, _, _ = observe([c])
        self.assertEqual(code, 0, output)
        self.assertIn("ANALYSIS-ONLY", output)


def replay():
    for identifier, path in RECORDED.items():
        code, output, _, _ = observe([fixture(f"c{identifier}.json")], paths=[path], closed=[fixture("pr1552.json")])
        print(f"CASE c{identifier} PATH {path} EXIT {code}\n{output}", end="\n")
    for name, kwargs in (
        ("READY-NOW c6558783744", {"comments": [fixture("c6558783744.json")], "paths": [RECORDED[6557223501]]}),
        ("open PR file", {"prs": [pull()], "files": {12: [{"filename": FILE}]}}),
    ):
        code, output, _, _ = observe(**kwargs)
        print(f"CONTROL {name} EXIT {code}\n{output}", end="\n")


if __name__ == "__main__":
    if sys.argv[1:] == ["--replay"]:
        replay()
    else:
        unittest.main()
