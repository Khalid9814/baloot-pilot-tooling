# Explicit submitted reports (A5-18)

The producer of a report, or the supervisor collecting it, submits its exact
task, relative path and generation through the existing health CLI. Report
writers for the historical `gaps/M/result.md`, `gaps/ST/result.md` and
`fix4/ST/RESULT.txt` examples live outside this repository; this CLI is their
explicit ingress. Health consumes the same registry in its production
`results_alerts` path. Nothing recursively scans worktrees or infers submission
from a filename or mtime.

Commands below describe the protocol; development does not run them against live
state. Supply absolute state/tasks roots belonging to the supervised task:

```bash
python3 sup/health_invariants.py --state /private/state --report-tasks /private/tasks --reports init
python3 sup/health_invariants.py --state /private/state --report-tasks /private/tasks --reports submit --report-task M --report-path gaps/M/result.md --report-generation attempt-1
python3 sup/health_invariants.py --state /private/state --report-tasks /private/tasks --reports list
python3 sup/health_invariants.py --state /private/state --report-tasks /private/tasks --reports read --report-id EXACT_ID
python3 sup/health_invariants.py --state /private/state --report-tasks /private/tasks --reports ack --report-id EXACT_ID --report-token EXACT_READ_TOKEN
```

`read` writes the actual report to stdout and only after complete delivery emits
the bound read receipt to stderr. A short/broken output or a report change during
delivery produces no new ticket. The token is a read-delivery receipt, not proof
of human comprehension or task completion. `ack` requires that exact current
report ID/token and matching current bytes. No `ack latest`, blanket ack or
`sup-results-seen` timestamp grants acknowledgement. Listing or resubmitting
descriptors never exposes an existing read token.

The ID binds task/path/generation/content SHA256/length/revision. Submitting the
same current identity is idempotent and retries durability; a different hash or
generation explicitly supersedes that task/path's current revision, creates an
unread ID and never inherits acknowledgement. Historical descriptors retain
their original read/ack state for audit; this registry does not archive the old
report contents or claim that superseded revisions were read. A superseded ID
cannot acknowledge its replacement. Unregistered files are not reports in this
protocol.

Health distinguishes an uninitialized registry (WARN adoption/configuration)
from an initialized empty registry (no known submissions), an incomplete init
(CRIT), and a lost initialized registry (CRIT, never reset empty). Initialization
is recoverable without clearing existing rows. Missing, changed, oversized,
nonregular or unreadable registered reports remain CRIT until their exact current
revision is restored or explicitly submitted. An unread current report is WARN.
Neither a registry row nor acknowledgement authorizes a merge or releases task
custody.

Reads pin directory descriptors, reject symlink ancestry/escape/nonregular leaves,
enforce a 1 MiB per-report limit before allocation and verify stable metadata.
Capture/hash occurs after acquiring the registry mutex, so a delayed submitter
cannot overwrite a newer acknowledged revision with bytes captured before its
turn. Registry writes use private temporary files, atomic replace and file/
directory fsync. Initialization also fsyncs each ancestor's parent before
descending, including existing entries when retrying a failed creation, so a
successful new state root is durable along with its registry and marker.
History is capped at 4096 descriptors/4 MiB and active current
content at 16 MiB; exceeding a budget requires explicit reviewed archival rather
than silent deletion. Health itself performs no writes.

Existing two flat-report fixture cases now explicitly submit/read/ack their
reports; every original assertion remains, with the obsolete timestamp policy
replaced by the requested individual receipt contract. New hosted cases cover
nested paths, independent acknowledgements, changed bytes/generation, failed
output, symlinks/FIFO/escape, malformed state, atomic failure/restart, concurrent
submissions and the actual health CLI-to-consumer journey.

Source qualification does not adopt reports already on a live machine. External
producer adoption and a reviewed inventory of existing reports are operational
acceptance under Issue #1. This change performs no live migration, delivery,
probe, activation, model call or production-state import. A5-19 and A6-21 remain
separate work in Issue #21.
