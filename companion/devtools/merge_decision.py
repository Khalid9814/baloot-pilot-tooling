#!/usr/bin/env python3
"""Versioned, read-only Ready/merge decision candidate; it never changes GitHub state."""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

REPO = "Khalid9814/baloot-platform"
RULESET_NAME = "main-protection"
MAX_API_CALLS = 100


class ObservationError(Exception):
    pass


class ApiClient:
    """Count every GitHub request and fail closed at a per-run hard limit."""

    def __init__(self, max_calls: int = MAX_API_CALLS):
        self.max_calls = max_calls
        self.calls_used = 0
        self.remaining_at_start: int | None = None

    def request(self, args: list[str]) -> object:
        if self.calls_used >= self.max_calls:
            raise ObservationError(f"per-run GitHub API call budget exhausted ({self.max_calls})")
        self.calls_used += 1
        try:
            result = subprocess.run(["gh", "api", *args], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ObservationError(f"GitHub transport failed ({type(exc).__name__})") from exc
        if result.returncode:
            detail = result.stderr.strip().splitlines()[:3]
            suffix = ": " + " | ".join(detail)[:500] if detail else ""
            raise ObservationError(f"GitHub API failed (exit {result.returncode}){suffix}")
        try:
            return json.loads(result.stdout)
        except (TypeError, ValueError) as exc:
            raise ObservationError("GitHub returned invalid JSON") from exc

    def start(self) -> int:
        quota = self.request(["rate_limit"])
        remaining = quota.get("resources", {}).get("core", {}).get("remaining") if isinstance(quota, dict) else None
        if not isinstance(remaining, int):
            raise ObservationError("GitHub core API remaining quota unavailable")
        self.remaining_at_start = remaining
        if remaining < 1000:
            raise ObservationError(f"GitHub core API remaining quota {remaining} is below the 1000 start threshold")
        return remaining


def _required_ruleset_checks(api: ApiClient) -> list[dict]:
    rulesets = api.request([f"repos/{REPO}/rulesets"])
    if not isinstance(rulesets, list):
        raise ObservationError("Repository ruleset list malformed")
    matches = [rule for rule in rulesets if rule.get("name") == RULESET_NAME and rule.get("enforcement") == "active"]
    if len(matches) != 1 or not isinstance(matches[0].get("id"), int):
        raise ObservationError("Active main-protection ruleset missing or ambiguous")
    ruleset = api.request([f"repos/{REPO}/rulesets/{matches[0]['id']}"])
    try:
        required = [check for rule in ruleset["rules"] if rule["type"] == "required_status_checks"
                    for check in rule["parameters"]["required_status_checks"]]
    except (KeyError, TypeError) as exc:
        raise ObservationError("Live required-check ruleset malformed") from exc
    if not required:
        raise ObservationError("Live ruleset has no required status checks")
    return [{"context": item.get("context"), "app_id": item.get("integration_id")} for item in required]


OBSERVATION_QUERY = """query($owner:String!,$repo:String!,$number:Int!){repository(owner:$owner,name:$repo){pullRequest(number:$number){headRefOid baseRefOid state mergeStateStatus author{login} files(first:100){nodes{path} pageInfo{hasNextPage}} comments(first:100){nodes{author{login} body createdAt} pageInfo{hasNextPage}} reviews(first:100){nodes{author{login} body submittedAt state commit{oid}} pageInfo{hasNextPage}} reviewThreads(first:100){nodes{isResolved} pageInfo{hasNextPage}} commits(last:1){nodes{commit{statusCheckRollup{contexts(first:100){nodes{__typename ... on CheckRun{databaseId name status conclusion startedAt checkSuite{id app{databaseId name}}} ... on StatusContext{context state createdAt}} pageInfo{hasNextPage}}}}}}}}}"""


def collect_observation(pr_number: int, api: ApiClient | None = None,
                        required_checks: list[dict] | None = None) -> dict:
    api = api or ApiClient()
    if api.remaining_at_start is None:
        api.start()
    if required_checks is None:
        required_checks = _required_ruleset_checks(api)
    result = api.request(["graphql", "-f", f"query={OBSERVATION_QUERY}", "-f", "owner=Khalid9814",
                          "-f", "repo=baloot-platform", "-F", f"number={pr_number}"])
    try:
        pr = result["data"]["repository"]["pullRequest"]
        for connection_name in ("files", "comments", "reviews", "reviewThreads"):
            connection = pr[connection_name]
            if connection["pageInfo"]["hasNextPage"]:
                raise ObservationError(f"{connection_name} exceed one-page cached observation")
        nodes = pr["commits"]["nodes"]
        rollup = nodes[-1]["commit"].get("statusCheckRollup") if nodes else None
        contexts = rollup["contexts"] if isinstance(rollup, dict) else {"nodes": [], "pageInfo": {"hasNextPage": False}}
        if contexts["pageInfo"]["hasNextPage"]:
            raise ObservationError("check runs exceed one-page cached observation")
    except (KeyError, TypeError, IndexError) as exc:
        raise ObservationError("GitHub GraphQL pull-request observation incomplete") from exc
    author = (pr.get("author") or {}).get("login")
    comments = [{"author": (item.get("author") or {}).get("login"), "body": item.get("body", ""),
                 "created_at": item.get("createdAt"), "source": "issue_comment"} for item in pr["comments"]["nodes"]]
    reviews = [{"author": (item.get("author") or {}).get("login"), "body": item.get("body", ""),
                "created_at": item.get("submittedAt"), "source": "review", "state": item.get("state"),
                "commit_sha": (item.get("commit") or {}).get("oid")} for item in pr["reviews"]["nodes"]]
    checks = []
    pending_contexts = []
    for item in contexts["nodes"]:
        if item.get("__typename") == "StatusContext":
            if item.get("state") in ("PENDING", "EXPECTED"):
                pending_contexts.append(item.get("context"))
            continue
        if item.get("__typename") != "CheckRun":
            continue
        suite = item.get("checkSuite") or {}
        app = suite.get("app") or {}
        workflow = suite.get("id") or app.get("name")
        checks.append({"id": item.get("databaseId"), "name": item.get("name"), "job_name": item.get("name"),
                       "workflow": str(workflow) if workflow is not None else None, "run_attempt": 1,
                       "app_id": app.get("databaseId"), "status": str(item.get("status", "")).lower(),
                       "conclusion": str(item.get("conclusion", "")).lower() or None,
                       "started_at": item.get("startedAt"), "head_sha": pr.get("headRefOid")})
        if checks[-1]["status"] in ("queued", "in_progress"):
            pending_contexts.append(checks[-1]["name"])
    return {
        "pr": {"head": pr.get("headRefOid"), "base": pr.get("baseRefOid"), "author": author,
               "mergeable_state": str(pr.get("mergeStateStatus", "")).lower(), "state": str(pr.get("state", "")).lower()},
        "head_after": pr.get("headRefOid"), "base_after": pr.get("baseRefOid"),
        "files": [item.get("path") for item in pr["files"]["nodes"]], "comments": comments + reviews,
        "reviews": reviews, "threads": pr["reviewThreads"]["nodes"], "ruleset_checks": required_checks,
        "check_runs": checks, "pending_checks": pending_contexts, "observation_error": None,
    }


def _valid_sha(value: object) -> bool:
    if not isinstance(value, str) or len(value) != 40:
        return False
    try:
        return len(bytes.fromhex(value)) == 20
    except ValueError:
        return False


def _exact_verdict(body: str, role: str, verdict: str, sha: str) -> bool:
    expected = f"{role} review {verdict} at head {sha}"
    return any(line == expected for line in body.splitlines())


def _author_posted_review_report(comment: dict, role: str, sha: str) -> bool:
    """Accept a full posted reviewer report from the PR author, not a reply echo."""
    body = comment.get("body")
    if comment.get("source") != "issue_comment" or not isinstance(body, str) or not _exact_verdict(body, role, "PASS", sha):
        return False
    lines = body.splitlines()
    if not lines:
        return False
    if role == "Claude":
        return (lines[0].startswith("## Claude independent review:") and "**Identity**" in lines
                and "**Commands and exit codes**" in lines)
    if role == "Codex":
        return (lines[0].startswith("## Codex independent AGENTS.md review") and "### Scope and checks" in lines)
    return False


def _has_role_pass(comments: list[dict], author: str | None, role: str, sha: str) -> bool:
    return any(_exact_verdict(item.get("body", ""), role, "PASS", sha)
               and (item.get("author") != author or _author_posted_review_report(item, role, sha))
               for item in comments if isinstance(item, dict))


def _has_changes_requested(body: str, sha: str) -> bool:
    suffix = f"review CHANGES REQUESTED at head {sha}"
    return any(line == suffix or line.endswith(" " + suffix) for line in body.splitlines())


def _bot_states(comments: list[dict]) -> list[dict]:
    states = []
    marker = "codex-review-state:v1"
    for comment in comments:
        body = comment.get("body")
        if comment.get("author") != "chatgpt-codex-connector[bot]" or not isinstance(body, str) or marker not in body:
            continue
        offset = body.find(marker) + len(marker)
        decoder = json.JSONDecoder()
        try:
            state, _ = decoder.raw_decode(body[offset:].lstrip())
        except (TypeError, ValueError):
            states.append({"malformed": True})
            continue
        if isinstance(state, dict):
            states.append(state)
        else:
            states.append({"malformed": True})
    return states


def _check_reason(observation: dict, head: str) -> list[str]:
    checks = observation.get("ruleset_checks")
    runs = observation.get("check_runs")
    if not isinstance(checks, list) or not checks or not isinstance(runs, list):
        return ["required_checks_unavailable"]
    reasons = []
    for check in checks:
        context, app_id = check.get("context"), check.get("app_id")
        if not isinstance(context, str) or not context or not isinstance(app_id, int):
            reasons.append("required_check_identity_unpinned")
            continue
        candidates = [run for run in runs if run.get("job_name") == context and run.get("app_id") == app_id]
        latest_started = max((run.get("started_at") or "" for run in candidates), default="")
        matching = [run for run in candidates if (run.get("started_at") or "") == latest_started]
        identities = {(run.get("workflow"), run.get("job_name"), run.get("app_id")) for run in matching}
        if not identities:
            reasons.append(f"required_check_missing:{context}")
            continue
        workflows = {identity[0] for identity in identities}
        if len(workflows) != 1:
            reasons.append(f"required_check_identity_ambiguous:{context}")
            continue
        latest_attempt = max((run.get("run_attempt", run.get("attempt", 1)) for run in matching), default=None)
        attempt_runs = [run for run in matching if run.get("run_attempt", run.get("attempt", 1)) == latest_attempt]
        run = max(attempt_runs, key=lambda item: (item.get("started_at") or "", item.get("id", 0)))
        if run.get("head_sha") != head:
            reasons.append(f"required_check_wrong_head:{context}")
        if run.get("status") in ("queued", "in_progress"):
            reasons.append(f"required_check_in_progress:{context}")
        elif (run.get("status"), run.get("conclusion")) != ("completed", "success"):
            reasons.append(f"required_check_not_success:{context}")
    for run in runs:
        if run.get("status") in ("queued", "in_progress"):
            reasons.append(f"check_in_progress:{run.get('workflow')}/{run.get('job_name')}")
    return sorted(set(reasons))


def decide(observation: dict, transition: str) -> dict:
    reasons = []
    pr = observation.get("pr") if isinstance(observation, dict) else None
    head = pr.get("head") if isinstance(pr, dict) else None
    base = pr.get("base") if isinstance(pr, dict) else None
    result_head = head if isinstance(head, str) else None
    if transition not in ("ready", "merge"):
        raise ValueError("transition must be ready or merge")
    if not isinstance(observation, dict):
        observation = {"observation_error": "observation is not an object"}
    if observation.get("observation_error"):
        reasons = [f"observation_error: {observation['observation_error']}"]
        return {"allow": False, "transition": transition, "head": result_head, "reasons": reasons, "evidence": {}}
    if not _valid_sha(head) or not _valid_sha(base):
        reasons.append("full_head_base_identity_unavailable")
    if not isinstance(pr, dict) or pr.get("state") != "open":
        reasons.append("pull_request_not_open")
    if not isinstance(pr, dict) or not isinstance(pr.get("author"), str) or not pr.get("author"):
        reasons.append("pull_request_author_unavailable")
    if observation.get("head_after") != head:
        reasons.append("head_changed_during_observation")
    if observation.get("base_after", base) != base:
        reasons.append("base_changed_during_observation")
    mergeability = pr.get("mergeable_state") if isinstance(pr, dict) else None
    pending_checks = bool(observation.get("pending_checks")) or any(
        isinstance(run, dict) and run.get("status") in ("queued", "in_progress")
        for run in observation.get("check_runs", []))
    if mergeability == "dirty":
        reasons.append("base_conflict_dirty")
    elif mergeability == "behind":
        reasons.append("base_behind")
    elif mergeability == "blocked":
        reasons.append("base_mergeability_blocked_checks_pending" if pending_checks else "base_mergeability_blocked")
    elif mergeability == "unknown":
        reasons.append("base_mergeability_unknown_checks_pending" if pending_checks else "base_mergeability_unknown")
    elif mergeability not in ("clean",):
        reasons.append(f"base_mergeability_{mergeability or 'unavailable'}")

    author = pr.get("author") if isinstance(pr, dict) else None
    comments = observation.get("comments") if isinstance(observation.get("comments"), list) else []
    reviews = observation.get("reviews") if isinstance(observation.get("reviews"), list) else []
    comments = comments + reviews
    reviewers = [comment for comment in comments if isinstance(comment, dict) and comment.get("author") and comment.get("author") != author]
    for role in ("Claude", "Codex"):
        if not _has_role_pass(comments, author, role, head):
            reasons.append(f"missing_exact_head_{role.lower()}_pass")
    if any(_has_changes_requested(comment.get("body", ""), head) for comment in reviewers):
        reasons.append("review_changes_requested_at_head")

    files = observation.get("files") if isinstance(observation.get("files"), list) else []
    governance = any(isinstance(path, str) and (path in ("AGENTS.md", "CLAUDE.md") or path.startswith("docs/agents/") or path.startswith(".codex/")) for path in files)
    if governance and not _has_role_pass(comments, author, "Codex", head):
        if "missing_exact_head_codex_pass" not in reasons:
            reasons.append("missing_exact_head_codex_pass")

    if transition == "merge":
        states = _bot_states(comments)
        if states and states[-1].get("malformed"):
            reasons.append("codex_review_state_malformed")
        matching = []
        security_matching = []
        for state in states:
            if not isinstance(state, dict):
                continue
            code = state.get("code_review")
            if isinstance(code, dict) and code.get("commit_sha") == head:
                matching.append(code)
            security = state.get("security_review")
            if isinstance(security, dict) and security.get("commit_sha") == head:
                security_matching.append(security)
        latest = matching[-1] if matching else None
        if latest is None or latest.get("status") != "completed":
            reasons.append("codex_review_state_not_completed_for_head")
        elif latest.get("has_unresolved_findings") is not False:
            reasons.append("codex_unresolved_findings")
        if security_matching:
            security = security_matching[-1]
            if security.get("status") != "completed":
                reasons.append("codex_security_review_state_not_completed_for_head")
            elif security.get("has_unresolved_findings") is not False:
                reasons.append("codex_unresolved_findings")
        threads = observation.get("threads")
        if not isinstance(threads, list):
            reasons.append("review_threads_unavailable")
        elif any(not isinstance(thread, dict) or thread.get("isResolved") is not True for thread in threads):
            reasons.append("unresolved_review_threads")
        reasons.extend(_check_reason(observation, head))

    evidence = {
        "base": base,
        "mergeable_state": mergeability,
        "base_mergeability_interpretation": ("checks_pending" if pending_checks and mergeability in ("unknown", "blocked")
                                              else mergeability),
        "independent_pass_roles": [role for role in ("Claude", "Codex") if _has_role_pass(comments, author, role, head)],
        "governance_files": governance,
        "unresolved_review_threads": sum(1 for thread in observation.get("threads", []) if isinstance(thread, dict) and thread.get("isResolved") is False),
        "required_checks": observation.get("ruleset_checks", []) if transition == "merge" else "deferred_until_merge_transition",
        "observation_non_atomic": True,
    }
    return {"allow": not reasons, "transition": transition, "head": result_head, "reasons": sorted(set(reasons)), "evidence": evidence}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pr", type=int)
    parser.add_argument("transition", choices=("ready", "merge"))
    args = parser.parse_args(argv)
    try:
        observed = collect_observation(args.pr)
    except ObservationError as exc:
        result = decide({"observation_error": str(exc)}, args.transition)
        print(json.dumps(result, sort_keys=True))
        return 2
    result = decide(observed, args.transition)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["allow"] else 3


if __name__ == "__main__":
    sys.exit(main())
