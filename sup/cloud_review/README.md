# Cloud review

`baloot-autoreview-cloud.sh` remains the CLI and runtime fence. It resolves an
explicit closure of six shell files plus one mandatory helper program,
`finding_targets.py`, from itself. It checks all seven as readable regular files
and runs `bash -n` on six shell files before imports or effects. Missing members
refuse with status 1 in preview and sourced local mode. Source only the entry
for helpers.
The loader also sets `CLOUD_REVIEW_DIR`; no module chooses code from `$A` or cwd.
The entry does not copy itself: its existing bounded timeout re-exec uses the
same entry path. There is no new snapshot mechanism or cross-version atomicity
claim for operators editing an executing checkout. Landed generations provide
immutable code roots. All seven files must ship beside the entry.

| Member | Concern | Execution |
| --- | --- | --- |
| candidates.sh | Input identity, current acceptance, candidate listing | Definitions before the source-only return |
| claims.sh | Review reservation/release and EXIT trap | At the original claim setup point |
| publication.sh | Leased effects, pending disposition identity, evidence/guidance | Definitions |
| followups.sh | Recoverable thread-keyed proposal publication | Definition, retaining its subshell body and private EXIT trap |
| collect-results.sh | Busy/deferred/pending result validation and reconciliation | Top-level stage, through final claim release |
| dispatch.sh | Free-session selection, policy, receipts, reservations and adapter disposition | Top-level stage after collection |

Shell bodies derive from extraction.json; revised stage ranges are read from
their historical copies in history/. The two stages are sourced
in the original shell, never wrapped in functions or new subshells. They share
the original globals (`A`, `AR`, `C`, `S`, `R`, `now`, job coordinates, evidence
identities and claim generation); the original pipeline/subshell scopes remain.
Runtime initialization, scan locking, reconciliation CLI, logging and observation
stay in the entry. The claim trap and release-before-dispatch ordering remain.
Modules are libraries/stages, not executable CLI entries.

`finding_targets.py` is an importable helper, not an extraction range. The entry
fence requires it before the first source; the source profile captures it and
callers supply a reader.

`extraction.json` maps zero-based half-open parent byte ranges to current file
ranges. Their concatenation reconstructs the complete 610-line parent and must
match its recorded SHA-256 (and Git blob when the parent is available).
`wiring.diff` is the audited delta after replacing extractions with named markers:
only closure preflight, path resolution and explicit source calls are added.
The initial landed fence and all remaining entry bytes are accounted for.

Run from the repository root:

```sh
env -u GIT_DIR -u GIT_WORK_TREE PYTHONDONTWRITEBYTECODE=1 python3 -m unittest -v sup.tests.test_cloud_review_extraction sup.tests.test_cloud_review_runtime
```

The extraction test checks byte accounting/reconstruction, all shell syntax,
Bash `declare -f`, the exact wiring delta, file sizes, and preserved existing test
IDs/assertions. Runtime tests use the existing offline review fixture and cover
closure refusal before effects, source-only behavior and entry-relative loading.
Existing cloud/local suites exercise evidence, deferred/pending identities,
followups, retries and dispatch against the extracted stages. Follow-only edits:
`test_audit8_b2_cloud.py` copies the closure into its private fixture;
`test_audit8_review_flow.py`, `test_audit8_b10_digest.py` and
`test_enforce_fix3.py` read `dispatch.sh` for their existing text/block checks.
No existing assertions or test IDs change.
