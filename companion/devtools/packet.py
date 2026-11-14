#!/usr/bin/env python3
"""Emit a DRAFT task packet with local impact and open-PR path candidates."""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

from common import git_output, repository_root


def physical_line_count(path: Path) -> int:
    data = path.read_bytes()
    return len(data.decode("utf-8", errors="surrogateescape").splitlines())


def markdown(value: str) -> str:
    return value.replace("|", "\\|").replace("`", "\\`")


def classify_hit(path: str, content: str) -> str:
    lower_path = path.lower()
    lower_text = content.lower()
    if (
        "/test/" in lower_path
        or "/tests/" in lower_path
        or "/integration_test/" in lower_path
        or ".spec." in lower_path
        or ".test." in lower_path
    ):
        return "tests"
    if "verify" in lower_path or lower_path.startswith("scripts/") or "/verifiers/" in lower_path:
        return "verifiers"
    if (
        lower_path.endswith("module.json")
        or lower_path.endswith("agents.md")
        or any(term in lower_text for term in ("pinned", "registry", "inventory", "allowlist", "sha256", "source_hash"))
    ):
        return "pinned lists / registries"
    return "other references"


def git_grep_candidates(repo: Path, rel_path: str) -> tuple[list[tuple[str, str]], str | None, str]:
    patterns = list(dict.fromkeys([rel_path, Path(rel_path).name]))
    argv = ["git", "-C", str(repo), "grep", "-n", "-I", "-F"]
    for pattern in patterns:
        argv.extend(["-e", pattern])
    argv.extend(["HEAD", "--"])
    result = subprocess.run(argv, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    command = " ".join(argv)
    if result.returncode == 1:
        return [], None, command
    if result.returncode:
        return [], result.stderr.strip() or f"git grep exited {result.returncode}", command
    hits: list[tuple[str, str]] = []
    for line in result.stdout.splitlines():
        match = re.match(r"^(.+?):\d+:(.*)$", line)
        if match:
            hits.append((match.group(1), match.group(2)))
        else:
            hits.append(("(unparsed git grep hit)", line))
    return hits, None, command


def github_repo_slug(repo: Path) -> str | None:
    result = git_output(repo, "remote", "get-url", "origin")
    if result.returncode:
        return None
    remote = result.stdout.strip()
    match = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", remote)
    return match.group(1) if match else None


def gh_api(endpoint: str) -> subprocess.CompletedProcess[str]:
    argv = [
        "gh",
        "api",
        "--paginate",
        endpoint,
        "--jq",
        'if type == "array" then .[] | if type == "object" then (.number // .filename // "__UNEXPECTED_RECORD__") else "__UNEXPECTED_RECORD__" end else "__UNEXPECTED_PAGE__" end',
    ]
    try:
        return subprocess.run(
            argv,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
    except OSError as exc:
        return subprocess.CompletedProcess(argv, 127, "", str(exc))


def open_pr_file_lists(repo: Path) -> tuple[dict[int, set[str]], str | None, str]:
    slug = github_repo_slug(repo)
    if not slug:
        return {}, "could not determine the GitHub owner/repository from origin", ""
    list_result = gh_api(f"repos/{slug}/pulls?state=open&per_page=100")
    if list_result.returncode:
        reason = list_result.stderr.strip() or f"gh api REST pulls exited {list_result.returncode}"
        return {}, reason, f"gh api REST repos/{slug}/pulls?state=open"
    numbers: list[int] = []
    malformed: list[str] = []
    for value in list_result.stdout.splitlines():
        value = value.strip()
        if not value:
            continue
        if value.isdigit():
            numbers.append(int(value))
        else:
            malformed.append(value)
    if malformed:
        return {}, f"ambiguous REST pulls response values: {', '.join(malformed[:3])}", f"gh api REST repos/{slug}/pulls"

    lists: dict[int, set[str]] = {}
    for number in numbers:
        files_result = gh_api(f"repos/{slug}/pulls/{number}/files?per_page=100")
        if files_result.returncode:
            reason = files_result.stderr.strip() or f"gh api REST pulls/{number}/files exited {files_result.returncode}"
            return lists, f"REST file list unavailable for PR #{number}: {reason}", f"gh api REST repos/{slug}/pulls/{number}/files"
        files: set[str] = set()
        for value in files_result.stdout.splitlines():
            value = value.strip()
            if value:
                if value.startswith("__UNEXPECTED_"):
                    return lists, f"ambiguous REST files response for PR #{number}: {value}", f"gh api REST repos/{slug}/pulls/{number}/files"
                files.add(value)
        lists[number] = files
    return lists, None, f"gh api REST pulls and pulls/N/files for {len(numbers)} open PRs"


def build_packet(repo: Path, requested_files: list[str]) -> tuple[str, bool]:
    expected: list[tuple[str, int | None, str | None]] = []
    invalid = False
    for raw in requested_files:
        candidate = Path(raw)
        path = (candidate if candidate.is_absolute() else repo / candidate).resolve()
        try:
            path.relative_to(repo)
        except ValueError:
            expected.append((raw, None, "path is outside the supplied worktree"))
            invalid = True
            continue
        if not path.is_file():
            expected.append((path.relative_to(repo).as_posix(), None, "file is unavailable"))
            invalid = True
            continue
        expected.append((path.relative_to(repo).as_posix(), physical_line_count(path), None))

    lines = [
        "# DRAFT — Task Packet (not task admission)",
        "",
        "Complete and verify every field before using this packet. Impact and PR matches below are candidates only.",
        "",
        "## Required Task Packet fields",
        "",
        "ISSUE_NUMBER: `<issue number, or explicit instruction to create one>`",
        "TASK_CODE: `<task code>`",
        "TASK_TITLE: `<task title>`",
        "BASE_BRANCH: `<explicit base branch>`",
        "WORK_BRANCH: `<explicit work branch>`",
        "EXPECTED_FILES:",
    ]
    for rel, count, issue in expected:
        if issue:
            lines.append(f"- `{markdown(rel)}` — line count unavailable: {markdown(issue)}")
        else:
            warning = " **WARNING: oversized (>600 physical lines); must not grow.**" if count is not None and count > 600 else ""
            lines.append(f"- `{markdown(rel)}` — {count} physical lines.{warning}")
    lines.extend(
        [
            "SAFETY_CHECK: `<scope-specific safety check and evidence>`",
            "Verification commands: `<commands with exit codes>`",
            "Commit message: `<clear message ending with required authorship trailer>`",
            "PR title: `<title>`",
            "PR body requirements: `<Summary, roadmap row, packet, Tests, Risks, README fields, authorship, and other task-specific fields>`",
            "Merge policy: `<explicit merge policy>`",
            "NEXT_TASK_CODE: `<known next code, or unknown>`",
            "NEXT_TASK_TITLE: `<known next title, or unknown>`",
            "README_IMPACT: `<UPDATE_REQUIRED or NONE>`",
            "README_IMPACT_REASON: `<evidence-based reason>`",
            "",
            "## Reviewer disposition (complete when repairing after a review)",
            "",
            "| Finding | Severity | Decision (fix/accepted/owner) | Paths | Regression evidence |",
            "|---|---|---|---|---|",
            "| `<finding>` | `<severity>` | `<fix / accepted / owner>` | `<paths>` | `<test or evidence>` |",
            "",
            "## Impact scan — candidate hits",
            "",
            "Search uses `git grep` over the committed worktree (`HEAD`) for each full path and basename. Hits need human confirmation; this scan is not proof of complete impact.",
        ]
    )

    for rel, _, issue in expected:
        lines.extend(["", f"### `{markdown(rel)}`"])
        if issue:
            lines.append(f"- Scan unavailable: {markdown(issue)}; impact is unknown.")
            continue
        hits, error, command = git_grep_candidates(repo, rel)
        lines.append(f"- Search command: `{markdown(command)}`")
        if error:
            lines.append(f"- Impact scan UNKNOWN: {markdown(error)}. Do not infer that there are no references.")
            continue
        if not hits:
            lines.append("- No path/basename candidates were returned by this `git grep` query; this is not proof of no impact.")
            continue
        grouped: dict[str, list[str]] = {}
        for path, content in hits:
            category = classify_hit(path, content)
            grouped.setdefault(category, []).append(f"`{markdown(path)}`: {markdown(content.strip())}")
        for category in ("tests", "verifiers", "pinned lists / registries", "other references"):
            values = grouped.get(category, [])
            if values:
                lines.append(f"- {category} candidates ({len(values)}):")
                lines.extend(f"  - {value}" for value in values)

    lines.extend(
        [
            "",
            "## Open PR file-list overlap — candidate paths",
            "",
            "Source: `gh api` REST `pulls` and `pulls/N/files` endpoints. GraphQL is not used.",
        ]
    )
    pr_lists, pr_error, pr_source = open_pr_file_lists(repo)
    lines.append(f"- Lookup: `{markdown(pr_source)}`")
    if pr_error:
        lines.append(f"- GitHub overlap status: **UNKNOWN** — {markdown(pr_error)}. Do not infer no overlap.")
        if pr_lists:
            lines.append("- Partial exact-path matches from completed REST responses (candidates only):")
            found_partial = False
            requested = {rel for rel, _, issue in expected if issue is None}
            for number, files in sorted(pr_lists.items()):
                overlap = sorted(requested & files)
                if overlap:
                    found_partial = True
                    lines.append(f"  - PR #{number}: " + ", ".join(f"`{markdown(path)}`" for path in overlap))
            if not found_partial:
                lines.append("  - No exact path match appeared in the partial results; overall overlap remains unknown.")
    else:
        requested = {rel for rel, _, issue in expected if issue is None}
        matches = [(number, sorted(requested & files)) for number, files in sorted(pr_lists.items()) if requested & files]
        lines.append(f"- REST enumeration completed for {len(pr_lists)} open PRs; exact-path matches are candidates, and code-line overlap is not evaluated.")
        if matches:
            for number, paths in matches:
                lines.append(f"  - PR #{number}: " + ", ".join(f"`{markdown(path)}`" for path in paths))
        else:
            lines.append("- No exact path candidates were found in the completed REST file lists; code-line overlap is not determined by this scan.")
    return "\n".join(lines) + "\n", invalid


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args(argv)
    try:
        repo = repository_root(args.worktree.resolve())
        packet, invalid = build_packet(repo, args.files)
    except (OSError, ValueError) as exc:
        print(f"FAIL_CLOSED: {exc}", file=sys.stderr)
        return 2
    sys.stdout.write(packet)
    return 1 if invalid else 0


if __name__ == "__main__":
    raise SystemExit(main())
