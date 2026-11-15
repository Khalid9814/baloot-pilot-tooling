# Effective completion enforcement

`merge_mode.effective_enforcement_mode` is a read-only description shared by the
independent merge gate, the installed-plan merge path, and health. It does not
accept a PR, authenticate a plan, verify completion, run a probe, or activate a
marker. The existing full candidate, current Owner, policy, and exact-head
completion checks remain authoritative.

Precedence preserves the existing gate behavior:

| Plan state | Independent marker/history | Effective completion path |
| --- | --- | --- |
| Installed, schema readable | Any | Full authenticated installed-plan completion is required |
| Lost after installation or unavailable | Any | Refuse; never fall back to staging |
| Never installed | Enforce | Require independent completion and persist activation before success |
| Never installed | Absent after activation, invalid marker/history | Refuse |
| Never installed | Virgin absent or explicit staged | Existing staged fallback, completion intentionally omitted |
| Never installed, explicit `--require-completion` | Any | Require full independent completion |

An installed-plan path previously ignored the independent marker, including an
invalid marker or lost activation configuration; that precedence is unchanged.
Health now says completion is required, with a WARN for staged/invalid fallback
configuration, rather than incorrectly claiming that installed-plan merges lack
completion. No-plan staged health remains CRIT. An `enforce` marker alone does
not establish a successful live probe.

`merge_probe.copy_state` deliberately retains `enforcement-plan-installed` and
omits the independent marker/history. Its preflight always passes
`--require-completion`, which already bypassed staged policy and required the full
completion verifier. The new tests verify that copying cannot downgrade this
explicit requirement and that a lost installed plan still refuses. Probe copying,
probe execution, and activation behavior are unchanged.

## Remaining A5-15 rollout work

This unit fixes the misleading health/shared-policy contract only. It does not
complete A5-15: explicit staged authorization with expiry, a bound executable
probe receipt, and a reviewed activation procedure remain outstanding. Legacy
staging is not silently removed, timed out, or treated as proof of qualification.
No probe or rollout is performed by a health read.

## A5-13 evidence

PR63 already normalizes temporary `agreement-replay-*` paths before computing
semantic action identity and retains the complete diagnostics separately. This
unit adds a connected regression through the real publisher, actual watchdog
consumer, and real delivery/cooldown/resolution logic. Changed observation time
and replay directory do not create another incident; a changed task, head, or
reason does. No new diagnostic normalization or ACK behavior is introduced.

All new tests are intended for GitHub-hosted qualification. Local validation is
static only and does not establish runtime success.
