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
Sealed-record discovery recognizes `*extraction.json`, the prep and baloot
closure records, `sup/checks/*.json`, `companion/manifest.json`, and the direct
frozen names `sup/tests/runtime-entry-inventory.json` and
`sup/checks/other-text-debt.json`. It also maps public entry paths to their
certificates when a certificate pins the entry only by digest, including the
prep, baloot, cmdlink, cloud-review, and extracted Python wrappers. The Sealed
files section uses the same bullet-list path syntax as Allowed files. A
standalone inline-code path remains accepted for compatibility; paths embedded
in prose do not declare sealed files. Each prep and baloot closure manifest is
also owned by its digest-pinning bootstrap entry.
