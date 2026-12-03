# Tooling pilot first-pass metric

The offline report is read-only and does not change pilot behavior.

## Definition

A claimed task is a result row whose claim stamp is in `[since, until)`. `attempted` counts rows and `issues` counts
distinct issue numbers; retries are separate attempts. Failures are counted by reason, using `unspecified` when absent.

Open PRs are `open`; closed, unmerged PRs are `closed`. A merged PR is `merged_first_pass` only if it has one commit,
the commit SHA equals the merged head SHA, and the author is exactly `tooling-pilot`. Other merged PRs are
`merged_later_commits`. A missing or unrecognized PR URL, or missing facts entry, is `no_pull_facts`; present invalid
facts refuse the report.

`first_pass` is the first-pass count; `first_pass_pct` divides it by all attempts. `merged_without_fix_pct` divides it
by merged PRs. When there are attempts but no merged PRs, `merged_without_fix_pct` is `0.0`; with no attempts it is
`null`. The Aqar baseline is 53%; the goal is 80% first-pass success.

## Input validation

Stamps must be valid UTC dates and times in `YYYYMMDDTHHMMSSZ` form. Recognized result filenames use that stamp as
the claim time. Out-of-window rows are skipped before opening their files. In-window result files must be regular,
readable, at most 4096 bytes, and contain strict UTF-8 JSON objects with a valid outcome and string-valued optional
fields. The pulls file must be a regular, readable file of at most 4194304 bytes and contain strict UTF-8 JSON with
an object root. Referenced facts must have valid state, merge flag, head SHA, and commit fields. A present null facts
entry is invalid; only a missing entry is counted as `no_pull_facts`.

Refusals print `first-pass report refused: <reason>` to stderr and exit with status 2. Unrecognized result filenames
are ignored and counted in `ignored_files`.

## Build facts and run

Build one JSON object keyed by PR number from `gh api repos/OWNER/REPO/pulls/NUMBER` (state, merged, and `head.sha`)
and `gh api --paginate repos/OWNER/REPO/pulls/NUMBER/commits` (commit SHA and `commit.author.name`). Use `jq` to
combine those fields into `pulls.json`; the report makes no network calls.

```sh
python3 -B sup/engine/first_pass.py \
  --results-dir /path/to/task-results --pulls /path/to/pulls.json \
  --since 20261201T000000Z --until 20261202T000000Z
```

Example output:

```json
{
  "attempted": 10,
  "failed_before_pr": {"task_setup_failed": 1},
  "first_pass": 5,
  "first_pass_pct": 50.0,
  "ignored_files": 2,
  "issues": 9,
  "merged": 7,
  "merged_without_fix_pct": 71.4,
  "pr_outcomes": {
    "merged_first_pass": 5,
    "merged_later_commits": 2,
    "open": 1,
    "closed": 1,
    "no_pull_facts": 0
  },
  "window": {"since": "20261201T000000Z", "until": "20261202T000000Z"}
}
```

## Limits

A task stopped before its result row is written is not counted. A human amend force-pushed under the pilot author
name cannot be detected. Repair rounds and merge-from-main commits count as later commits. The historical `sup/kpi.sh`
ratio uses the Baloot log and has a different source.
