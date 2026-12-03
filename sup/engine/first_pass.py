"""Read-only first-pass task report for the tooling pilot."""
# LIBRARY_ADMISSION: Strict JSON decoding | json | json.loads(parse_constant) |
#   Python 3.12 json docs and decision_inventory.py#_reject_json_constant checked 2026-12-02 | sup/engine/first_pass.py
# LIBRARY_ADMISSION: URL parsing | urllib.parse | urlsplit |
#   Python 3.12 urllib.parse docs checked 2026-12-02 | sup/engine/first_pass.py
# LIBRARY_ADMISSION: Bounded file reads | repo:sup/scope_production/storage.py#read_regular |
#   storage.py#read_regular checked 2026-12-02 | sup/engine/first_pass.py
import argparse
from collections import Counter
from datetime import datetime
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

RESULT_LIMIT = 4096
PULLS_LIMIT = 4194304
RESULT_NAME = re.compile(r"[0-9]+-[0-9]{8}T[0-9]{6}Z\.json")
STAMP = re.compile(r"[0-9]{8}T[0-9]{6}Z")
SHA = re.compile(r"[0-9a-fA-F]{40}")


class Refusal(ValueError):
    """An input cannot be used for a report."""


def _decode(raw, refusal):
    from decision_inventory import _reject_json_constant

    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_reject_json_constant)
    except (UnicodeDecodeError, ValueError, RecursionError) as error:
        raise Refusal(refusal) from error


def _stamp(value):
    if not STAMP.fullmatch(value):
        raise Refusal("stamp must be YYYYMMDDTHHMMSSZ")
    try:
        return datetime.fromisoformat(value[:8] + "T" + value[9:15] + "+00:00")
    except ValueError as error:
        raise Refusal("stamp must be a valid UTC date and time") from error


def _result_name(name):
    match = RESULT_NAME.fullmatch(name)
    if not match:
        return None
    issue, stamp = name[:-5].split("-", 1)
    return issue, _stamp(stamp)


def _read_result(path, read_regular):
    name = path.name
    try:
        raw = read_regular(path, RESULT_LIMIT)
    except (OSError, ValueError) as error:
        raise Refusal(f"task result {name} unreadable or over 4096 bytes") from error
    value = _decode(raw, f"task result {name} is not UTF-8 JSON")
    if not isinstance(value, dict) or value.get("outcome") not in ("success", "failure"):
        raise Refusal(f"task result {name} has invalid shape")
    if "reason" in value and not isinstance(value["reason"], str):
        raise Refusal(f"task result {name} has invalid shape")
    if "pr_url" in value and not isinstance(value["pr_url"], str):
        raise Refusal(f"task result {name} has invalid shape")
    return value


def _pull_shape(value):
    if not isinstance(value, dict):
        return False
    if value.get("state") not in ("open", "closed") or type(value.get("merged")) is not bool:
        return False
    if not isinstance(value.get("head"), str) or not SHA.fullmatch(value["head"]):
        return False
    commits = value.get("commits")
    if not isinstance(commits, list):
        return False
    for commit in commits:
        if not isinstance(commit, dict):
            return False
        if not isinstance(commit.get("sha"), str) or not SHA.fullmatch(commit["sha"]):
            return False
        if not isinstance(commit.get("author"), str):
            return False
    if value["merged"] and not commits:
        return False
    return True


def _pull_number(url):
    try:
        path = urlsplit(url).path
    except ValueError:
        return None
    parts = path.split("/")
    if len(parts) != 5 or parts[0] != "" or parts[3] != "pull":
        return None
    if not parts[1] or not parts[2] or not re.fullmatch(r"[0-9]+", parts[4]):
        return None
    return parts[4]


def report(results_dir, pulls_path, since, until):
    """Return first-pass metrics for claim stamps in [since, until)."""
    start = _stamp(since)
    end = _stamp(until)
    if start >= end:
        raise Refusal("window since must be before until")
    from scope_production.storage import read_regular

    try:
        paths = list(Path(results_dir).iterdir())
    except OSError as error:
        raise Refusal("results directory unreadable") from error
    rows = []
    ignored = 0
    for path in paths:
        parsed = _result_name(path.name)
        if parsed is None:
            ignored += 1
            continue
        issue, claimed = parsed
        if not start <= claimed < end:
            continue
        row = _read_result(path, read_regular)
        rows.append((issue, row))

    try:
        pulls_raw = read_regular(pulls_path, PULLS_LIMIT)
    except (OSError, ValueError) as error:
        raise Refusal("pull facts unreadable or over 4194304 bytes") from error
    pulls = _decode(pulls_raw, "pull facts is not UTF-8 JSON")
    if not isinstance(pulls, dict):
        raise Refusal("pull facts has invalid shape")

    failures = Counter()
    outcomes = Counter()
    issues = set()
    for issue, row in rows:
        issues.add(issue)
        if row["outcome"] == "failure":
            failures[row.get("reason", "unspecified")] += 1
            continue
        number = _pull_number(row.get("pr_url", ""))
        if number is None or number not in pulls:
            outcomes["no_pull_facts"] += 1
            continue
        facts = pulls[number]
        if not _pull_shape(facts):
            raise Refusal(f"pull facts {number} has invalid shape")
        if facts["state"] == "open":
            outcomes["open"] += 1
        elif not facts["merged"]:
            outcomes["closed"] += 1
        elif (len(facts["commits"]) == 1 and facts["commits"][0]["sha"] == facts["head"]
              and facts["commits"][0]["author"] == "tooling-pilot"):
            outcomes["merged_first_pass"] += 1
        else:
            outcomes["merged_later_commits"] += 1

    first_pass = outcomes["merged_first_pass"]
    merged = first_pass + outcomes["merged_later_commits"]
    attempted = len(rows)
    return {
        "window": {"since": since, "until": until},
        "attempted": attempted,
        "issues": len(issues),
        "first_pass": first_pass,
        "first_pass_pct": round(100 * first_pass / attempted, 1) if attempted else None,
        "failed_before_pr": dict(sorted(failures.items())),
        "pr_outcomes": {key: outcomes[key] for key in (
            "merged_first_pass", "merged_later_commits", "open", "closed", "no_pull_facts"
        )},
        "merged": merged,
        "merged_without_fix_pct": (
            round(100 * first_pass / merged, 1) if merged else (0.0 if attempted else None)
        ),
        "ignored_files": ignored,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", required=True)
    parser.add_argument("--pulls", required=True)
    parser.add_argument("--since", required=True, type=_stamp)
    parser.add_argument("--until", required=True, type=_stamp)
    args = parser.parse_args(argv)
    since = args.since.strftime("%Y%m%dT%H%M%SZ")
    until = args.until.strftime("%Y%m%dT%H%M%SZ")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    try:
        value = report(args.results_dir, args.pulls, since, until)
    except Refusal as error:
        print(f"first-pass report refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(value, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
