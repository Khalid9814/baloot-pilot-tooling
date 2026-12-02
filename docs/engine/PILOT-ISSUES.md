# Tooling pilot issue template

Describe the requested change and its acceptance criteria.

## Allowed files

- `path/to/file`

## Acceptance

- [ ] Named test proves the expected behavior.

Every pilot issue must contain the exact `## Allowed files` heading (an issue
without it, or with a restyled heading, fails before any change is kept). List
each file the agent may change as a backticked bullet under it, one path per bullet; a bullet may end with one note
in parentheses, for example `` - `docs/x.md` (new) ``. Any other heading or bold
label naming "allowed files", or a bullet in another shape, fails the run as not
parseable; changes to paths that are not listed fail it too. Mentioning allowed
files in plain prose is fine.

Before adding an issue to the queue, run this from a checkout of the baseline
ref:

```sh
python3 -I -B sup/engine/spec_preflight.py SPEC ROOT REF
```

A spec needs a `## Required libraries` section, a `## LIBRARY_ADMISSION`
section, a `## Named test` table, and a `## File budgets` table with columns
`file`, `current lines`, and `added lines`. The optional `## Sealed files`
section lists pinned allowed paths and names the applicable update recipe in
prose. Refusals print as `spec check: MESSAGE`. The checker counts production
budgets only for `.py` and `.sh` files outside `sup/tests/`; test budgets use
the test total. Library admission rows are checked structurally against the
issue's Required libraries section, with receipts derived from that section.
The checker temporarily sets its required-libraries flag through a
process-wide environment patch and imports the patch helper dynamically.
Sealed-record discovery currently recognizes `*extraction.json`, the two
closure records, `sup/checks/*.json`, and the runtime-entry inventory and
other-text-debt frozen records. It does not yet recognize
`sup/prep/behavior-revisions.json` or `sup/baloot/current-wiring.json`.
Inline code paths in the Sealed files section count as declarations, including
when they appear in prose.
