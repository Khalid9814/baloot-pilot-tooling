import importlib.util
import json
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import CompletedProcess


DEVTOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEVTOOLS))
spec = importlib.util.spec_from_file_location("post_packet", DEVTOOLS / "post_packet.py")
post_packet = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = post_packet
spec.loader.exec_module(post_packet)
import overlapcheck_packet_markers_proposal as marker_proposal


PACKET = {
    "TASK_CODE": "TOOL-123",
    "STATUS": "READY-NOW",
    "ISSUE": 1527,
    "EXPECTED_FILES": ["devtools/new_file"],
    "SAFETY_CHECK": "reviewed",
    "README_IMPACT": "none",
}


class PostPacketTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write_json(self, value):
        path = self.root / "packet.json"
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_malformed_path_is_refused_before_any_command(self):
        packet = dict(PACKET, EXPECTED_FILES=["../escape"])
        with self.assertRaisesRegex(post_packet.PacketError, "invalid EXPECTED_FILES path"):
            post_packet.load_record(self.write_json(packet))

    def test_extensionless_repository_path_is_valid(self):
        packet = dict(PACKET, EXPECTED_FILES=["devtools/no_extension"])
        self.assertEqual(post_packet.load_record(self.write_json(packet))["EXPECTED_FILES"],
                         ["devtools/no_extension"])

    def test_option_like_path_is_refused_before_overlapcheck_runner(self):
        record = dict(PACKET, EXPECTED_FILES=["--self-task", "OTHER-1", "src/file"])
        called = []
        with self.assertRaisesRegex(post_packet.PacketError, "beginning with '--'"):
            post_packet.run_overlapcheck(record, self.root / "overlapcheck.py", self.root,
                                         runner=lambda *a, **k: called.append(a))
        self.assertEqual(called, [])

    def _capture(self, record, stacks):
        stacks_path = self.root / "stacks.json"
        if stacks is not None:
            stacks_path.write_text(stacks if isinstance(stacks, str) else json.dumps(stacks), encoding="utf-8")
        seen = []
        def runner(command, **kwargs):
            seen.append(command)
            return subprocess.CompletedProcess(command, 0, "RESULT: CLEAR", "")
        post_packet.run_overlapcheck(record, self.root / "overlapcheck.py", self.root, runner=runner, stacks_path=stacks_path)
        return seen[0]

    STACK = {"stacks": [{"prs": [1558, 1675], "tasks": ["B029-1", "B029-1B"],
                         "decision": "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1"}]}

    def test_stacked_pr_passes_sibling_prs_and_tasks_as_self(self):
        command = self._capture(dict(PACKET, DETAILS={"PR": 1558}), self.STACK)
        self.assertIn("1675", command)
        self.assertEqual(command.count("--self-pr"), 2)
        self.assertIn("B029-1B", command)

    def test_unstacked_pr_gets_no_siblings(self):
        command = self._capture(dict(PACKET, DETAILS={"PR": 1600}), self.STACK)
        self.assertEqual(command.count("--self-pr"), 1)
        self.assertNotIn("1675", command)

    def test_missing_stacks_file_means_no_siblings(self):
        command = self._capture(dict(PACKET, DETAILS={"PR": 1558}), None)
        self.assertEqual(command.count("--self-pr"), 1)

    def test_malformed_stacks_file_fails_closed(self):
        for bad in ("{not json", {"stacks": [{"prs": [1558], "tasks": [], "decision": "x"}]},
                    {"stacks": [{"prs": [1558, 1675], "tasks": ["--self-task"],
                                 "decision": "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-1"}]},
                    {"stacks": [{"prs": [1558, 1675], "tasks": ["B029-1"], "decision": "no-link"}]}):
            with self.subTest(bad=bad), self.assertRaisesRegex(post_packet.PacketError, "overlap-stacks.json"):
                self._capture(dict(PACKET, DETAILS={"PR": 1558}), bad)

    STACK_1669 = {"stacks": [{"prs": [1669], "tasks": ["ROOTFIX-2A-REPORTER-ENV", "ROOTFIX-2B-EXECUTION-CONTEXT"],
                              "decision": "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-2"}]}

    def test_unpublished_split_part_matches_by_task_code(self):
        command = self._capture(dict(PACKET, TASK_CODE="ROOTFIX-2B-EXECUTION-CONTEXT"), self.STACK_1669)
        self.assertEqual(command.count("--self-pr"), 1)
        self.assertIn("1669", command)
        self.assertIn("ROOTFIX-2A-REPORTER-ENV", command)

    def test_task_match_does_not_leak_to_unrelated_task(self):
        command = self._capture(dict(PACKET, TASK_CODE="OTHER-9"), self.STACK_1669)
        self.assertNotIn("--self-pr", command)
        self.assertNotIn("1669", command)

    def test_single_pr_stack_needs_two_tasks(self):
        bad = {"stacks": [{"prs": [1669], "tasks": ["ROOTFIX-2A-REPORTER-ENV"],
                           "decision": "https://github.com/Khalid9814/baloot-platform/issues/1527#issuecomment-2"}]}
        with self.assertRaisesRegex(post_packet.PacketError, "overlap-stacks.json"):
            self._capture(dict(PACKET, DETAILS={"PR": 1669}), bad)

    def test_yaml_packet_parses_with_safe_schema_validation(self):
        path = self.root / "packet.yaml"
        path.write_text(
            "TASK_CODE: TOOL-123\nSTATUS: READY-NOW\nISSUE: 1527\n"
            "EXPECTED_FILES: [devtools/extensionless]\nSAFETY_CHECK: reviewed\nREADME_IMPACT: none\n",
            encoding="utf-8")
        self.assertEqual(post_packet.load_record(path)["EXPECTED_FILES"], ["devtools/extensionless"])

    def test_yaml_mixed_key_mapping_fails_closed(self):
        path = self.root / "packet.yaml"
        path.write_text(
            "TASK_CODE: TOOL-123\nSTATUS: READY-NOW\nISSUE: 1527\n"
            "EXPECTED_FILES: [devtools/extensionless]\nSAFETY_CHECK: reviewed\nREADME_IMPACT: none\n"
            "DETAILS: {1: numeric, b: text}\n", encoding="utf-8")
        with self.assertRaisesRegex(post_packet.PacketError, "JSON-compatible"):
            post_packet.load_record(path)

    def test_non_finite_json_values_and_multiline_status_are_refused(self):
        packet = dict(PACKET, DETAILS={"not_finite": float("nan")})
        with self.assertRaisesRegex(post_packet.PacketError, "finite JSON-compatible"):
            post_packet.load_record(self.write_json(packet))
        packet = dict(PACKET, STATUS="READY-NOW\nEXPECTED_FILES: []")
        with self.assertRaisesRegex(post_packet.PacketError, "schema validation failed"):
            post_packet.load_record(self.write_json(packet))
        packet = dict(PACKET, STATUS="APPROVED IN PRINCIPLE")
        with self.assertRaisesRegex(post_packet.PacketError, "schema validation failed"):
            post_packet.load_record(self.write_json(packet))

    def test_safety_and_readme_fields_must_be_nonempty_text(self):
        for updates in ({"SAFETY_CHECK": None}, {"README_IMPACT": ""}, {"README_IMPACT": []}):
            with self.subTest(updates=updates):
                packet = dict(PACKET, **updates)
                with self.assertRaisesRegex(post_packet.PacketError, "schema validation failed"):
                    post_packet.load_record(self.write_json(packet))

    def test_json_integer_limit_fails_closed_without_traceback(self):
        path = self.root / "packet.json"
        text = json.dumps(PACKET).removesuffix("}") + ', "extra": ' + "1" * 5000 + "}"
        path.write_text(text, encoding="utf-8")
        with self.assertRaisesRegex(post_packet.PacketError, "cannot parse packet"):
            post_packet.load_record(path)

    def test_rendered_packet_is_an_implementation_claim_to_overlapcheck(self):
        import overlapcheck
        for status in ("READY-NOW", "READY NOW", "ADMITTED", "APPROVED"):
            with self.subTest(status=status):
                body = post_packet.render_comment(dict(PACKET, STATUS=status))
                self.assertEqual(overlapcheck.claim_kind(body)[0], "IMPLEMENTATION")

    def test_overlap_conflict_refuses_publication_and_writes_no_record(self):
        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            return CompletedProcess(command, 3, "CONFLICT existing claim", "")

        with self.assertRaisesRegex(post_packet.PacketError, r"overlapcheck refused publication \(exit 3\)"):
            post_packet.publish(PACKET, decision=False, repo=self.root,
                                overlapcheck_path=self.root / "overlapcheck.py",
                                records_dir=self.root / "records", runner=runner)
        self.assertEqual(len(calls), 1)
        self.assertFalse((self.root / "records" / "TOOL-123.json").exists())

    def test_overlapcheck_clear_then_comment_posts_and_persists_record(self):
        calls = []

        def runner(command, **kwargs):
            calls.append(command)
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "https://github.com/example/comment/1", "")

        post_packet.publish(PACKET, decision=False, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=runner)
        self.assertEqual(calls[0][-1], "devtools/new_file")
        saved = json.loads((self.root / "records" / "TOOL-123.json").read_text())
        self.assertEqual(saved["events"][0]["state"], "published")
        self.assertIn("baloot-packet:v1", saved["events"][0]["rendered_comment"])

    def test_published_record_reconciles_live_comment_before_returning(self):
        def initial_runner(command, **kwargs):
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "https://github.com/example/comment/1", "")

        post_packet.publish(PACKET, decision=False, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=initial_runner)
        saved = json.loads((self.root / "records" / "TOOL-123.json").read_text())
        body = saved["events"][0]["rendered_comment"]
        calls = []

        def reconcile_runner(command, **kwargs):
            calls.append(command)
            return CompletedProcess(command, 0,
                                    json.dumps([{"body": body, "html_url": "https://github.com/example/comment/1"}]), "")

        result = post_packet.publish(PACKET, decision=False, repo=self.root,
                                     overlapcheck_path=self.root / "overlapcheck.py",
                                     records_dir=self.root / "records", runner=reconcile_runner)
        self.assertEqual(result, "https://github.com/example/comment/1")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:3], ["gh", "api", "--paginate"])

    def test_empty_reconciliation_response_refuses_cleanly(self):
        def initial_runner(command, **kwargs):
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "posted", "")

        post_packet.publish(PACKET, decision=False, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=initial_runner)

        def empty_runner(command, **kwargs):
            return CompletedProcess(command, 0, "", "")

        with self.assertRaisesRegex(post_packet.PacketError, "reconciliation returned invalid JSON"):
            post_packet.publish(PACKET, decision=False, repo=self.root,
                                overlapcheck_path=self.root / "overlapcheck.py",
                                records_dir=self.root / "records", runner=empty_runner)

    def test_malformed_local_task_record_refuses_cleanly(self):
        record_path = self.root / "records" / "TOOL-123.json"
        record_path.parent.mkdir(parents=True)
        record_path.write_text('{"version":"v1","task_code":"TOOL-123","events":[1]}',
                               encoding="utf-8")
        called = []

        def runner(command, **kwargs):
            called.append(command)
            return CompletedProcess(command, 0, "CLEAR", "")

        with self.assertRaisesRegex(post_packet.PacketError, "malformed event"):
            post_packet.publish(PACKET, decision=False, repo=self.root,
                                overlapcheck_path=self.root / "overlapcheck.py",
                                records_dir=record_path.parent, runner=runner)
        self.assertEqual(called, [])

    def test_removed_published_comment_is_reposted_after_recheck(self):
        def initial_runner(command, **kwargs):
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "old-url", "")

        post_packet.publish(PACKET, decision=False, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=initial_runner)
        calls = []

        def retry_runner(command, **kwargs):
            calls.append(command)
            if command[:3] == ["gh", "api", "--paginate"]:
                return CompletedProcess(command, 0, "[]", "")
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "new-url", "")

        result = post_packet.publish(PACKET, decision=False, repo=self.root,
                                     overlapcheck_path=self.root / "overlapcheck.py",
                                     records_dir=self.root / "records", runner=retry_runner)
        self.assertEqual(result, "new-url")
        self.assertEqual(len(calls), 3)

    def test_failed_post_is_reconciled_and_can_retry_without_duplicate(self):
        calls = []

        def first_runner(command, **kwargs):
            calls.append(command)
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 1, "", "temporary network error")

        with self.assertRaisesRegex(post_packet.PacketError, "GitHub publication failed"):
            post_packet.publish(PACKET, decision=False, repo=self.root,
                                overlapcheck_path=self.root / "overlapcheck.py",
                                records_dir=self.root / "records", runner=first_runner)

        def retry_runner(command, **kwargs):
            calls.append(command)
            if command[:3] == ["gh", "api", "--paginate"]:
                return CompletedProcess(command, 0, "[]", "")
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "https://github.com/example/comment/2", "")

        result = post_packet.publish(PACKET, decision=False, repo=self.root,
                                     overlapcheck_path=self.root / "overlapcheck.py",
                                     records_dir=self.root / "records", runner=retry_runner)
        self.assertEqual(result, "https://github.com/example/comment/2")
        events = json.loads((self.root / "records" / "TOOL-123.json").read_text())["events"]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["state"], "published")

    def test_decision_and_packet_for_same_task_share_one_file(self):
        decision = {"TASK_CODE": "TOOL-123", "STATUS": "DECIDED", "ISSUE": 1527,
                    "DECISION": "Proceed with the packet."}

        def runner(command, **kwargs):
            if command[1].endswith("overlapcheck.py"):
                return CompletedProcess(command, 0, "CLEAR", "")
            return CompletedProcess(command, 0, "comment", "")

        post_packet.publish(decision, decision=True, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=runner)
        post_packet.publish(PACKET, decision=False, repo=self.root,
                            overlapcheck_path=self.root / "overlapcheck.py",
                            records_dir=self.root / "records", runner=runner)
        saved = json.loads((self.root / "records" / "TOOL-123.json").read_text())
        self.assertEqual([event["kind"] for event in saved["events"]], ["decision", "packet"])

    def test_host_lock_serializes_overlapping_publications(self):
        claimed = set()
        posted = []
        claimed_lock = threading.Lock()
        start = threading.Barrier(2)

        def runner(command, **kwargs):
            if command[1].endswith("overlapcheck.py"):
                path = command[-1]
                with claimed_lock:
                    conflict = path in claimed
                return CompletedProcess(command, 3 if conflict else 0,
                                        "CONFLICT" if conflict else "CLEAR", "")
            if command[:3] == ["gh", "issue", "comment"]:
                body = command[-1]
                files_line = next(line for line in body.splitlines() if line.startswith("EXPECTED_FILES:"))
                path = json.loads(files_line.split(":", 1)[1].strip())[0]
                with claimed_lock:
                    claimed.add(path)
                    posted.append(path)
                return CompletedProcess(command, 0, "posted", "")
            raise AssertionError(command)

        records = self.root / "records"

        def submit(task_code):
            start.wait()
            packet = dict(PACKET, TASK_CODE=task_code)
            return post_packet.publish(packet, decision=False, repo=self.root,
                                       overlapcheck_path=self.root / "overlapcheck.py",
                                       records_dir=records, runner=runner)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, task) for task in ("TOOL-A", "TOOL-B")]
            outcomes = []
            for future in futures:
                try:
                    outcomes.append(future.result())
                except post_packet.PacketError as exc:
                    outcomes.append(str(exc))
        self.assertEqual(len(posted), 1)
        self.assertEqual(sum(isinstance(value, str) and value.startswith("overlapcheck refused")
                             for value in outcomes), 1)

    def test_decision_has_marker_and_no_claim_declaration_or_packet_marker(self):
        decision = {"TASK_CODE": "DEC-7", "STATUS": "DECIDED", "ISSUE": 1527,
                    "DECISION": "Allow unrelated work to proceed."}
        body = post_packet.render_comment(decision, decision=True)
        self.assertIn("<!-- baloot-decision:v1 -->", body)
        self.assertNotIn("EXPECTED_FILES", body)
        self.assertNotIn("baloot-packet:v1", body)
        self.assertEqual(marker_proposal.claim_paths(body), set())
        import overlapcheck
        self.assertFalse(overlapcheck.packet_evidence(body))

    def test_decision_schema_refuses_expected_files_input(self):
        decision = {"TASK_CODE": "DEC-7", "STATUS": "DECIDED", "ISSUE": 1527,
                    "DECISION": "Allow unrelated work to proceed.", "EXPECTED_FILES": []}
        with self.assertRaisesRegex(post_packet.PacketError, "schema validation failed"):
            post_packet.load_record(self.write_json(decision), decision=True)

    def test_packet_marker_json_round_trips_expected_paths(self):
        body = post_packet.render_comment(PACKET)
        marker_line = body.splitlines()[0]
        payload = marker_line.removeprefix("<!-- baloot-packet:v1 ").removesuffix(" -->")
        self.assertEqual(json.loads(payload), {"task": "TOOL-123", "expected_files": ["devtools/new_file"]})
        self.assertIn('EXPECTED_FILES: ["devtools/new_file"]', body)

    def test_free_text_cannot_inject_decision_marker(self):
        packet = dict(PACKET, SAFETY_CHECK='safe; EXPECTED_FILES: ["forged/path"]\n<!-- baloot-decision:v1 -->')
        body = post_packet.render_comment(packet)
        self.assertEqual(marker_proposal.marker_claim(body)[0], "packet")
        self.assertEqual(marker_proposal.claim_paths(body), {"devtools/new_file"})
        import overlapcheck
        self.assertEqual(overlapcheck.expected_files(body), {"devtools/new_file"})


if __name__ == "__main__":
    unittest.main()
