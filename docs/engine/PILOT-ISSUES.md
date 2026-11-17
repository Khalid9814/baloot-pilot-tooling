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
