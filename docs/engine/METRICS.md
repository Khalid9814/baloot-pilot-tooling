# Tooling pilot first-pass metric

This report is offline and read-only. It does not change pilot behavior.

## Definition

A claimed task is a task-result row whose claim stamp is in `[since, until)`.
`attempted` counts rows and `issues` counts distinct issue numbers. A retry is
another attempt. Failures are counted in `failed_before_pr` by reason, using
`unspecified` when no reason is recorded.

A success row is classified using the PR facts supplied by the operator:

- Open PRs are `open`; closed, unmerged PRs are `closed`.
- A merged PR is `merged_first_pass` only when it has one commit, that commit
  SHA equals the merged head SHA, and its author is `tooling-pilot`.
- Other merged PRs are `merged_later_commits`.
- A missing PR URL, an unrecognized PR URL, or a URL with no matching facts
  entry is `no_pull_facts`. A present facts entry with an invalid shape refuses
  the report.

`first_pass` is `merged_first_pass`; `first_pass_pct` divides it by all
attempts. `merged_without_fix_pct` divides it by merged PRs and preserves the
historical ratio for comparison. Empty denominators produce `null`.

The Aqar baseline is 53%; the goal is 80% first-pass success.

## Input validation and refusals

The report accepts only UTC stamps with valid calendar dates and times. It
uses the timestamp in each recognized result filename as the claim time and
filters by the requested window before opening the file. Recognized result
files outside the window are ignored, even if their contents are malformed or
unreadable. In-window result files must be regular readable files of at most
4096 bytes and contain strict UTF-8 JSON objects with a valid outcome and
string-valued optional fields. The pulls file must be a regular readable file
of at most 4194304 bytes and contain strict UTF-8 JSON with an object root.
Referenced pull facts must match the required state, merge flag, head SHA, and
commits shape. An explicit null facts entry is present but invalid; only a
missing entry contributes to `no_pull_facts`.

Input refusals print `first-pass report refused: <reason>` to stderr and exit
with status 2. Files without a recognized result filename are ignored and
counted in `ignored_files`.

## Build facts and run

Build one JSON object keyed by PR number. For every `pr_url` in the results,
fetch the pull facts with `gh api repos/OWNER/REPO/pulls/NUMBER` (state,
merged, and `head.sha`) and `gh api --paginate
repos/OWNER/REPO/pulls/NUMBER/commits` (each commit SHA and
`commit.author.name`). Use `jq` to combine each PR's state, merged flag, head
SHA, and commits array into the object. Save it as `pulls.json`; the report
itself makes no network calls.

```sh
python3 -B sup/engine/first_pass.py \
  --results-dir /path/to/task-results --pulls /path/to/pulls.json \
  --since 20261201T000000Z --until 20261202T000000Z
```

Example output:

```json
{
  "attempted": 10,
  "first_pass": 5,
  "first_pass_pct": 50.0,
  "issues": 9,
  "merged": 7,
  "merged_without_fix_pct": 71.4
}
```

## Limits

A task stopped before its result row is written is not counted. A human amend
that is force-pushed under the pilot author name cannot be detected. Repair
rounds and merge-from-main commits count as later commits. The historical
`sup/kpi.sh` ratio uses the Baloot log and differs in source from this report.
No pilot behavior changed.
