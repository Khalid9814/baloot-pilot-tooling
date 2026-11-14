import contextlib
import io
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import merge_decision
from merge_decision import decide


HEAD = "a" * 40
BASE = "b" * 40
OLD = "c" * 40


def observation():
    return {
        "pr": {"head": HEAD, "base": BASE, "author": "author", "mergeable_state": "clean", "state": "open"},
        "head_after": HEAD,
        "base_after": BASE,
        "files": ["src/app.py"],
        "comments": [
            {"author": "claude-reviewer", "body": f"Claude review PASS at head {HEAD}"},
            {"author": "codex-reviewer", "body": f"Codex review PASS at head {HEAD}"},
            {"author": "chatgpt-codex-connector[bot]", "body": f'<!-- codex-review-state:v1 {{"code_review":{{"commit_sha":"{HEAD}","has_any_findings":false,"has_unresolved_findings":false,"status":"completed"}}}} -->'},
        ],
        "threads": [],
        "ruleset_checks": [{"context": "build", "app_id": 1}],
        "check_runs": [{"name": "build", "job_name": "build", "app_id": 1, "workflow": "CI.yml", "status": "completed", "conclusion": "success", "head_sha": HEAD, "attempt": 1, "id": 1}],
        "observation_error": None,
    }


class MergeDecisionTests(unittest.TestCase):
    def test_clean_observation_allows(self):
        result = decide(observation(), "merge")
        self.assertTrue(result["allow"], result["reasons"])

    def test_1668_cloud_pass_plus_open_codex_changes_requested_denies(self):
        obs = observation()
        obs["comments"].append({"author": "codex-reviewer", "body": f"Codex review CHANGES REQUESTED at head {HEAD}"})
        self.assert_denies(obs, "review_changes_requested_at_head")

    def test_changes_requested_from_any_reviewer_role_denies(self):
        obs = observation()
        obs["comments"].append({"author": "external-reviewer", "body": f"Independent review CHANGES REQUESTED at head {HEAD}"})
        self.assert_denies(obs, "review_changes_requested_at_head")

    def test_stale_pass_on_older_head_denies(self):
        obs = observation()
        obs["comments"] = [c for c in obs["comments"] if "PASS" not in c["body"]]
        obs["comments"].append({"author": "claude-reviewer", "body": f"Claude review PASS at head {OLD}"})
        self.assert_denies(obs, "missing_exact_head_claude_pass")

    def test_author_reply_mentioning_review_and_sha_is_not_verdict(self):
        obs = observation()
        obs["comments"] = [c for c in obs["comments"] if "Claude review" not in c["body"]]
        obs["comments"].append({"author": "author", "body": f"Thanks, Claude review PASS at head {HEAD}"})
        self.assert_denies(obs, "missing_exact_head_claude_pass")

    def test_author_reply_lookalikes_still_deny_ready(self):
        obs = observation()
        obs["comments"] = [
            {"author": "author", "body": f"Claude review PASS at head {HEAD}\nCodex review PASS at head {HEAD}"}
        ]
        result = decide(obs, "ready")
        self.assertFalse(result["allow"])
        self.assertIn("missing_exact_head_claude_pass", result["reasons"])
        self.assertIn("missing_exact_head_codex_pass", result["reasons"])

    def test_real_verdicts_from_review_bodies_allow_ready(self):
        obs = observation()
        fixture_path = Path(__file__).parent / "fixtures" / "merge-decision-pr-1671-verdicts.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        obs["pr"]["head"] = fixture["head"]
        obs["pr"]["author"] = fixture["author"]
        obs["head_after"] = fixture["head"]
        obs["comments"] = fixture["comments"]
        obs["reviews"] = []
        result = decide(obs, "ready")
        self.assertTrue(result["allow"], result["reasons"])

    def test_mergeability_states_have_distinct_reasons(self):
        expected = {
            "unknown": "base_mergeability_unknown",
            "blocked": "base_mergeability_blocked",
            "dirty": "base_conflict_dirty",
            "behind": "base_behind",
        }
        for state, reason in expected.items():
            with self.subTest(state=state):
                obs = observation()
                obs["pr"]["mergeable_state"] = state
                result = decide(obs, "ready")
                self.assertFalse(result["allow"])
                self.assertIn(reason, result["reasons"])

    def test_unknown_mergeability_with_pending_checks_is_labeled_separately(self):
        expected = {
            "unknown": "base_mergeability_unknown_checks_pending",
            "blocked": "base_mergeability_blocked_checks_pending",
        }
        for state, reason in expected.items():
            with self.subTest(state=state):
                obs = observation()
                obs["pr"]["mergeable_state"] = state
                obs["pending_checks"] = ["build"]
                result = decide(obs, "ready")
                self.assertIn(reason, result["reasons"])
                self.assertNotIn("base_conflict_dirty", result["reasons"])
                self.assertNotIn("base_behind", result["reasons"])

    def test_api_client_hard_call_budget(self):
        api = merge_decision.ApiClient(max_calls=1)
        with patch.object(merge_decision.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout="{}")) as run:
            api.request(["graphql"])
            with self.assertRaisesRegex(merge_decision.ObservationError, "budget exhausted"):
                api.request(["graphql"])
        self.assertEqual(api.calls_used, 1)
        run.assert_called_once()

    def test_api_client_refuses_start_below_rate_limit_floor(self):
        api = merge_decision.ApiClient()
        response = SimpleNamespace(returncode=0, stdout=json.dumps({"resources": {"core": {"remaining": 999}}}))
        with patch.object(merge_decision.subprocess, "run", return_value=response) as run:
            with self.assertRaisesRegex(merge_decision.ObservationError, "below the 1000 start threshold"):
                api.start()
        self.assertEqual(api.calls_used, 1)
        run.assert_called_once()

    def test_governance_pr_needs_explicit_codex_pass(self):
        obs = observation()
        obs["files"] = ["docs/agents/policy.md"]
        obs["comments"] = [c for c in obs["comments"] if "Codex review PASS" not in c["body"]]
        self.assert_denies(obs, "missing_exact_head_codex_pass")

    def test_api_error_is_observation_error(self):
        obs = observation()
        obs["observation_error"] = "comments endpoint failed"
        result = decide(obs, "merge")
        self.assertFalse(result["allow"])
        self.assertEqual(result["reasons"], ["observation_error: comments endpoint failed"])

    def test_later_codex_finding_after_pass_denies(self):
        obs = observation()
        obs["comments"].append({"author": "chatgpt-codex-connector[bot]", "body": f'<!-- codex-review-state:v1 {{"code_review":{{"commit_sha":"{HEAD}","has_any_findings":true,"has_unresolved_findings":true,"status":"completed"}}}} -->'})
        self.assert_denies(obs, "codex_unresolved_findings")

    def test_codex_state_marker_from_non_bot_does_not_count(self):
        obs = observation()
        for comment in obs["comments"]:
            if "codex-review-state:v1" in comment["body"]:
                comment["author"] = "author"
        self.assert_denies(obs, "codex_review_state_not_completed_for_head")

    def test_same_head_codex_security_finding_denies(self):
        obs = observation()
        obs["comments"].append({"author": "chatgpt-codex-connector[bot]", "body": f'<!-- codex-review-state:v1 {{"security_review":{{"commit_sha":"{HEAD}","has_unresolved_findings":true,"status":"completed"}}}} -->'})
        self.assert_denies(obs, "codex_unresolved_findings")

    def test_check_name_collision_between_workflows_denies(self):
        obs = observation()
        obs["check_runs"].append({"name": "build", "job_name": "build", "app_id": 1, "workflow": "Other.yml", "status": "completed", "conclusion": "failure", "head_sha": HEAD, "attempt": 1, "id": 2})
        self.assert_denies(obs, "required_check_identity_ambiguous:build")

    def test_head_change_between_observation_and_decision_denies(self):
        obs = observation()
        obs["head_after"] = OLD
        self.assert_denies(obs, "head_changed_during_observation")

    def test_queued_required_check_denies(self):
        obs = observation()
        obs["check_runs"][0]["status"] = "queued"
        obs["check_runs"][0]["conclusion"] = None
        self.assert_denies(obs, "required_check_in_progress:build")

    def test_non_hex_head_is_rejected(self):
        obs = observation()
        obs["pr"]["head"] = "g" * 40
        self.assert_denies(obs, "full_head_base_identity_unavailable")

    def test_base_change_during_observation_denies(self):
        obs = observation()
        obs["base_after"] = OLD
        self.assert_denies(obs, "base_changed_during_observation")

    def test_unresolved_review_thread_denies(self):
        obs = observation()
        obs["threads"] = [{"isResolved": False}]
        self.assert_denies(obs, "unresolved_review_threads")

    def test_cli_exit_zero_for_allow(self):
        with patch.object(merge_decision, "collect_observation", return_value=observation()), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(merge_decision.main(["42", "merge"]), 0)

    def test_cli_exit_three_for_deny(self):
        obs = observation()
        obs["comments"] = []
        with patch.object(merge_decision, "collect_observation", return_value=obs), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(merge_decision.main(["42", "merge"]), 3)

    def test_cli_exit_two_for_observation_error(self):
        with patch.object(merge_decision, "collect_observation", side_effect=merge_decision.ObservationError("API failed")), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(merge_decision.main(["42", "merge"]), 2)

    def assert_denies(self, obs, reason):
        result = decide(obs, "merge")
        self.assertFalse(result["allow"], result)
        self.assertIn(reason, result["reasons"])


if __name__ == "__main__":
    unittest.main()
