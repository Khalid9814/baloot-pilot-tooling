#!/usr/bin/env python3
"""Read-only comparison of the candidate and current host decisions for open PRs."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from merge_decision import ApiClient, ObservationError, _bot_states, _required_ruleset_checks, collect_observation, decide

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "autoreview" / "merge-decision-shadow.log"
REPO = "Khalid9814/baloot-platform"
LEGACY_REQUIRED = set("governance-validators api-privacy-runtime-tests api-runtime-verification rule-engine-bootstrap runtime-recovery-007g-smoke otp-attempt-budget-real-postgres game-protocol-contract-index rec-01a-real-postgres stab-001a-qualification stab-001a-storage p0-real-postgres-e2e".split())


OPEN_QUERY = """query($owner:String!,$repo:String!){repository(owner:$owner,name:$repo){pullRequests(first:100,states:OPEN){nodes{number headRefOid} pageInfo{hasNextPage}}}}"""


def legacy_autoreview(obs: dict) -> bool:
    head = obs["pr"]["head"]
    comments = [item.get("body", "") for item in obs["comments"]]
    has_claude = any(f"Claude review PASS at head {head}" in body for body in comments)
    has_changes = any(f"review CHANGES REQUESTED at head {head}" in body for body in comments)
    governance = any(path in ("AGENTS.md", "CLAUDE.md") or path.startswith(("docs/agents/", ".codex/")) for path in obs["files"])
    has_codex = any(f"Codex review PASS at head {head}" in body for body in comments)
    return bool(obs["head_after"] == head and has_claude and not has_changes and (not governance or has_codex))


def legacy_mergewatch(obs: dict) -> bool:
    head = obs["pr"]["head"]
    if obs["head_after"] != head:
        return False
    comments = [item.get("body", "") for item in obs["comments"]]
    if any(f"review CHANGES REQUESTED at head {head}" in body for body in comments):
        return False
    # Mirrors claude-gate.py's display-name-only latest check selection and fixed list.
    latest = {}
    for check in sorted(obs["check_runs"], key=lambda item: (item.get("started_at") or "", item.get("id", 0))):
        latest[check.get("name")] = check
    if any((latest.get(name) or {}).get("status") != "completed" or (latest.get(name) or {}).get("conclusion") != "success" for name in LEGACY_REQUIRED):
        return False
    other_bad = any(name not in LEGACY_REQUIRED and (item.get("status") != "completed" or item.get("conclusion") not in ("success", "skipped", "cancelled", "neutral")) for name, item in latest.items())
    if other_bad:
        return False
    states = _bot_states([{**comment, "author": "chatgpt-codex-connector[bot]"} for comment in obs["comments"]])
    code_states = [state.get("code_review") for state in states if isinstance(state, dict) and isinstance(state.get("code_review"), dict)]
    bot = code_states[-1] if code_states else None
    if not bot or bot.get("commit_sha") != head or bot.get("status") != "completed" or bot.get("has_unresolved_findings") is not False:
        return False
    # Current mergewatch asks only for the first 100 threads.
    return not any(thread.get("isResolved") is False for thread in obs["threads"][:100])


def run_shadow(api: ApiClient | None = None) -> list[dict]:
    api = api or ApiClient()
    remaining_start = api.start()
    opened_response = api.request(["graphql", "-f", f"query={OPEN_QUERY}", "-f", "owner=Khalid9814", "-f", "repo=baloot-platform"])
    try:
        opened_page = opened_response["data"]["repository"]["pullRequests"]
        opened = opened_page["nodes"]
        if opened_page["pageInfo"]["hasNextPage"]:
            raise ObservationError("open pull-request list exceeds bounded 100-PR scan")
    except (KeyError, TypeError) as exc:
        raise ObservationError("open pull-request list unavailable") from exc
    required_checks = _required_ruleset_checks(api)
    rows = []
    observation_cache = {}
    fixture_items = []
    for item in opened:
        number = item["number"]
        row = {"pr": number, "listed_head": item.get("headRefOid")}
        try:
            if number not in observation_cache:
                observation_cache[number] = collect_observation(number, api=api, required_checks=required_checks)
            obs = observation_cache[number]
            if number == 1671:
                for entry in obs["comments"]:
                    body = entry.get("body", "")
                    if "Claude review PASS at head " in body or "Codex review PASS at head " in body:
                        fixture_items.append({key: entry.get(key) for key in ("author", "body", "source", "created_at", "commit_sha")})
            ready_now = legacy_autoreview(obs)
            merge_now = legacy_mergewatch(obs)
            ready_candidate = decide(obs, "ready")
            merge_candidate = decide(obs, "merge")
            row.update({
                "legacy_autoreview": ready_now,
                "candidate_ready": ready_candidate["allow"],
                "ready_reasons": ready_candidate["reasons"],
                "mergeability_state": obs["pr"].get("mergeable_state"),
                "base_mergeability_interpretation": ready_candidate["evidence"].get("base_mergeability_interpretation"),
                "legacy_mergewatch": merge_now,
                "candidate_merge": merge_candidate["allow"],
                "merge_reasons": merge_candidate["reasons"],
                "disagreements": [
                    *(["ready"] if ready_now != ready_candidate["allow"] else []),
                    *(["merge"] if merge_now != merge_candidate["allow"] else []),
                ],
            })
        except (ObservationError, RuntimeError, KeyError, TypeError, ValueError) as exc:
            row.update({"observation_error": str(exc), "legacy_autoreview": "unknown", "candidate_ready": "unknown",
                        "legacy_mergewatch": "unknown", "candidate_merge": "unknown", "disagreements": ["observation_error"]})
        rows.append(row)
    fixture_dir = ROOT / "devtools" / "tests" / "fixtures"
    fixture_dir.mkdir(parents=True, exist_ok=True)
    if any(row["pr"] == 1671 for row in rows):
        fixture = {"pr": 1671, "head": observation_cache.get(1671, {}).get("pr", {}).get("head"), "comments": fixture_items}
        (fixture_dir / "merge-decision-pr-1671-verdicts.json").write_text(json.dumps(fixture, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    api_report = {"calls_used": api.calls_used, "hard_budget": api.max_calls, "core_remaining_at_start": remaining_start,
                  "observation_cache_entries": len(observation_cache)}
    rows.append({"run_metadata": api_report})
    return rows


def main() -> int:
    try:
        rows = run_shadow()
    except ObservationError as exc:
        print(f"shadow refused/failed: {exc}")
        return 2
    metadata = rows.pop()
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "api": metadata["run_metadata"], "rows": rows}, sort_keys=True) + "\n")
    print(f"wrote {LOG}")
    print("PR | mergeability | legacy ready | candidate ready | legacy merge | candidate merge | disagreement | Ready reasons")
    for row in rows:
        details = row.get("merge_reasons")
        if details is None:
            details = [row["observation_error"]] if row.get("observation_error") else []
        print(f"#{row['pr']} | {row.get('mergeability_state', 'unobserved')} | {row.get('legacy_autoreview')} | {row.get('candidate_ready')} | {row.get('legacy_mergewatch')} | {row.get('candidate_merge')} | {','.join(row['disagreements']) or '-'} | {'; '.join(row.get('ready_reasons', [])) or '-'}")
    print(f"disagreements={sum(bool(row['disagreements']) for row in rows)} open_prs={len(rows)}")
    print(f"API calls used={metadata['run_metadata']['calls_used']}/{metadata['run_metadata']['hard_budget']} core remaining at start={metadata['run_metadata']['core_remaining_at_start']} cached observations={metadata['run_metadata']['observation_cache_entries']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
