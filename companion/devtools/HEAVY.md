# Heavy-run provenance on khalidWorks

`heavy.sh COMMAND [ARGS...]` streams the command synchronously. Existing
`submit COMMAND`, `status JOB_ID`, and `wait JOB_ID` commands remain available.
The two shared `/tmp/baloot-heavy-{1,2}.lock` slots are unchanged.

Every synchronous or submitted attempt has its own
`/tmp/baloot-heavy-jobs/job-JOB_ID/receipt.json`. The synchronous runner prints
the receipt path to stderr; `submit` prints its job ID and `status` includes the
receipt path. Async output remains in `output.log`, and `wait` prints it.
Synchronous output stays on the caller's streams. Existing `command`, `state`,
`pid`, `exit-code`, and async `output.log` files retain their roles.

Receipts start as ineligible UNKNOWN records and are replaced atomically at
completion. A new invocation always creates a new job directory; it does not
reuse or overwrite an earlier attempt. Preserve completed receipts together
with their logs when collecting evidence; `/tmp` is not archival storage.
The shell validates the completed record before publishing a terminal state;
a worker crash with a pending/missing record produces UNKNOWN and exit 76;
already recorded suspension remains `INVALID_SUSPENDED` and exit 75.
`slot-waiting` marks an actual unsuccessful pass over both slot locks and is
removed on admission; the public queued/running state names are unchanged.

| Wrapper exit | Meaning |
| --- | --- |
| 0 | Uncontaminated child exit 0, with complete observable provenance. |
| Child exit | Ordinary completed child result, subject to the reserved codes below. |
| 75 | `INVALID_SUSPENDED`: a logged STOP overlaps the run and its process ancestry. |
| 76 | `INVALID_UNKNOWN`: missing, malformed, changed or incomplete provenance, observer failure, or qualification admission timeout. |
| 77 | Ordinary child returned reserved code 75 or 76; inspect its raw exit in the receipt. |
| 125 | Existing `lost` worker / unavailable completion record behavior. |

`child_exit_code` and `raw_exit_code` retain Python's exact child return code
(negative for a signal). Ordinary signal exits use Bash's `128 + signal`
wrapper convention. `exit_code` is the wrapper result. `state` remains
`succeeded`/`failed` for normal results and becomes `INVALID_SUSPENDED` or
`INVALID_UNKNOWN` for infrastructure-invalid results. A submitted job's
`wait` propagates that wrapper code.

Only `validity=VALID` with `evidence_eligible=true` can be interpreted as child
pass/fail evidence. Codes 75 and 76 must never be interpreted as a product or
test failure, a passing test, or a killed mutant. The raw child exit alone
cannot qualify evidence. A missing/incomplete receipt or lost worker is also
ineligible. No old receipt is retroactively qualified by this change.

Receipt fields include `start_utc`, `end_utc`, monotonic timestamps,
`load1_start`, `load1_end`, `suspended`, `suspended_intervals`,
`loadgov_intervals` (including unrelated events and per-root ancestry result),
`loadgov_log_range` (path, inode/device, start/end byte coverage, event line
range and content SHA-256), `process_tree` (PID/start ticks, PPID and observed
relations), boot ID, command, cwd, slot, worker/child PIDs, validity and errors.

The worker samples `/proc` every 0.1 s, retaining PID/start-tick identities and
descendants after reparenting. It samples the gated child before releasing its
command, and persists the lineage when observed identities change. Children
receive their attempt's path in `BALOOT_HEAVY_RECEIPT`. STOP roots can match a
run descendant or an ancestor containing the
run. A root that cannot be resolved fails UNKNOWN; a root proved unrelated
does not invalidate the attempt. Unrelated ancestry requires an identity
observed before the STOP timestamp, so a reused PID first seen afterward
cannot silently qualify the run. Open matching STOP intervals are suspended.
The journal includes a STOP before the window when its RESUME overlaps it.
Log timestamps have one-second precision, so RESUME is conservatively rounded
up by one second. The full original log prefix and file identity must survive
until completion; rotation, truncation, rewriting and incomplete records fail
closed. Dry governor records are retained but do not claim actual signals.

This observes the unchanged governor log as present at completion. The old
logger records roots and counts, not each signalled PID or signal success;
short-lived or unobserved roots therefore yield UNKNOWN. It cannot attribute
unlogged signals or journal entries appended after completion. A valid receipt
does not grant immunity from the governor or prove absence of other signals.

## Qualification admission and reruns

Use `heavy.sh --qualify COMMAND`, `heavy.sh --qualify submit -- COMMAND`,
`heavy.sh submit --qualify -- COMMAND`, or `BALOOT_QUALIFY=1 heavy.sh COMMAND`.
After obtaining a shared slot, the worker waits at most 1,200 seconds for
**load1 < 14** and no `.loadhold`, rechecking every two seconds. The existing
slot queue wait is separate from this bound. An unreadable load/HOLD fails
UNKNOWN. Timeout writes a receipt with no child exit; the child never starts.

An invalid attempt automatically prints its validity, wrapper/raw exits,
receipt path and `RERUN_REQUIRED`. Start a new invocation for the required
rerun and retain both receipts. A rerun after `INVALID_SUSPENDED` is an
infrastructure rerun, independent of the child's outcome. There is no automatic
retry loop. Qualification does not exempt a tree from STOP or change
`loadgov.py`, its thresholds, selection or signal policy.

`supervise.py` prints `HEAVY-PROVENANCE: INVALID_SUSPENDED last24h=N` after
its existing P0 header, counting completed receipts by their end UTC. It also
reports unreadable receipts.

Defaults are the `loadgov.log` and `.loadhold` beside `heavy.sh`, and
`/tmp/baloot-heavy-jobs` for receipts. Trusted local isolation overrides are
`BALOOT_LOADGOV_LOG`, `BALOOT_LOADHOLD`, and `BALOOT_HEAVY_JOB_DIR`; the receipt
records the selected journal path. Tests use private copies/locks/logs and
synthetic journal events, without signalling the live governor or workloads.
