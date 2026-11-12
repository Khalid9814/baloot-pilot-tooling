# PILOT-ENFORCE v53 evidence contracts

Author implementation only. No independent review or successful case-a end-to-end qualification is asserted. The approved v53 file stays byte-identical and is not installed by these tools. Queue dispatch remains separate. Isolation stays shadow; all Git shim sources stay commented.

## Consumer and review

`bash sup/selftest.sh` runs `bash sup/enforcement-selftest.sh`, which runs every Python test under sup/tests, including 0B/0D/0E/0C, packet agreement, plan routing and isolation tests. Shell syntax is checked by selftest as well. Actual GitHub historical-check probes need reachable api.github.com; their failure remains a selftest failure. The author does not waive it.

Offline integration selects external tooling with `PILOT_TEST_TOOLS_ROOT`, the directory containing both `devtools/` and `sknana-tools/`. It defaults to `/home/khalid/work/codex-tasks` (installed live tools); use `PILOT_TEST_TOOLS_ROOT=/home/khalid/work/devtools2-wt` for audit9 integration. The enforcement runner exports `CODEX_TASKS_DEVTOOLS` from that root when no explicit override exists. Gate, speed, slot-runner and synchronization fixtures use this same checkout; fixture-specific overrides remain available. Tests run inside `test-isolated.sh` with the source and live filesystem read-only and only their temporary directory writable.

The final receipt is JSON. `status` must be FINAL; `plan_sha256` must be the exact v53 SHA-256; `plan_approval` must be `ledger:2026-11-11T08:05:41Z#L2328` (that timestamp has multiple owner blocks). `files` maps every path returned by plan_receipt.inventory to its current SHA-256. `parts` contains exactly 0A, 0B, 0D, 0E, 0C, with id, full commit, author {agent, model, instance}, assessment {commit, instance, complete:true}, and reviews. Every part requires Claude and a non-author Codex, with distinct named instances, outcome PASS, the exact part commit, files_sha256 and evidence {url, sha256}. G148: files_sha256 is the SHA-256 of the final files map encoded with json.dumps(files, sort_keys=True, separators=(',', ':')). Both the receipt review metadata and cited review JSON must contain this same inventory digest, reviewer, commit and outcome. A changed final inventory requires fresh independent reviews. Assessment never substitutes for a review. `cases` has exactly a through z; each has positive and negative objects {exit_code:0, evidence:<URL>, sha256}. Evidence is re-read and hashed. The existing legacy text receipt only serves pre-v53 fixtures; it cannot make v53 executable.

The exact raw v53 plan plus its chained owner approval and this final reviewed receipt derive executability. No editing enforcement_status or authority.status in the approved file is necessary or accepted. Until all proof/reviews exist, choose prints NO_TASK. No FINAL receipt is supplied by the author.

## Completion records

The authoritative TSV header is:

```
row_id	slice_id	kind	attempt	supersedes	utc_date	outcome	evidence_url	evidence_sha256	who
```

These are actual tab separators. All ten fields are required. Attempts start at 1, increase in file order, and supersede the immediately previous row id; attempt 1 uses `-`. An identifiable malformed row invalidates that slice, including an earlier PASS. No legacy URL-only record authorizes v53. Unknown slice ids are retained as problems. Kinds/outcomes follow the plan. Evidence artifacts are JSON on an exact repository blob URL (full commit SHA) or a #1527 issuecomment URL. Files and comment bodies are hash-verified; a GitHub account/comment never proves an owner answer.

COMMAND artifacts contain slice_id, outcome PASS, the exact check_command, run_id, exit_code 0, output and output_sha256. REVIEWED_RECORD findings contain slice_id, outcome PASS, author {agent,model,instance}, and review_url. The independent review at that URL names slice_id, finding sha256, acceptance text, outcome PASS and reviewer {agent,model,instance}, with a different instance. The finding does not include a hash of its own future review (avoids circular hashes). DERIVED records close only from their named done inputs. Census/split closure also checks children.

Ordinary owner rows cite `ledger:<UTC timestamp>[#L<header line>]` and hash the exact chained block without its trailing newline. They require the verbatim question and answer and item identity. Ambiguous multiple answers are unresolved. The chain is checked against all current owner inventory first. OWN-GH records cite hash-bound JSON {pr,head,diff,ledger}; OWN-MERGE rows cite the exact chained MERGE-APPROVAL block. The sole exact approval parser remains ledger-approval-check.sh. No owner ledger/chain record is written by the completion verifier.

## PR and local gate evidence

A plan PR has (slice_id) in title and body; ensure-plan-token corrects a missing body token before open and refuses wrong-task tokens. EXT/pre-plan identity follows the exact title/whole-branch rule. A body links one `MERGE_RECORD: <URL> <sha256>` line. Its JSON includes slice_id, objective, head, author, complete author_assessment, agreement {url,sha256}, finding_sha256, independent_review (PASS, same head/objective, non-author identity), and two published PASS decisions (model Claude and Codex, same head, published_url). A pre-plan or EXT review can name its task code. Plan agreements are rechecked through the existing packet_agreement verifier; an absent snapshot input/check never falls back to live attestation.

Required GitHub CI must be green on the merge head. Heavy rows have exactly six TSV columns: UTC, full head, branch, archived-log SHA-256, heavy/light/post-merge-main, archived path. record-gate-pass archives nonempty bytes content-addressed, refuses a changed existing archive, serializes append and propagates failure. Git merge-tree proves every update-branch merge between the last heavy head and the merge head; a non-merge delta needs a new heavy row. A class-(a) light basis never waives GitHub CI, review, owner approvals or the SERVER-SPLIT exclusion. The two-timeout route remains closed. EXT post-merge completion needs a main/post-merge-main row at its merge SHA, or a class-(a) disposition after a recorded failed attempt; no marker/log prose substitutes.

## Locks, freeze, requests

Persistent locks are codex-tasks/locks/<path-sha256>.json, all-or-nothing under a kernel flock, then bound to the actual created PR. Unknown API/file/slot state keeps locks and escalates. OPEN PR age never releases one. Claims without a PR need >6 h, no live systemd prep slot and no open writer of that path. Final packet paths must declare every known lock and a measured near-600 non-growth or split. BLOCKED/HARD_LIMIT holders keep locks; 24h .reminder outbox files name frozen slices. The supervisor publishes the reminder; these tools never post #1527 automatically. Superseding decisions are hash-bound #1527 LOCK_SUPERSEDED JSON records with matching holder/path/PR, supervisor role, successor and successor_regates:true, referenced by baloot-state/lock-decisions/<path-sha256>.json.

The release freeze derives from re-audit admission history/live claims/open PRs and ends only at verified GO completion. Outside merges are observed from the full Git graph and invalidate the binding; a later re-audit must cover the observed main. Queue/EXT and export merges are subject to freeze. Exact owner exceptions need the bound owner record; no general exception is inferred.

owner-request.json serializes one outstanding question. Requests require up-to-date, green, independently reviewed heads. Ruleset pause precedes owner-merge pause, then the named B3B successor, then .github priority. Pauses expire at 12h and cannot re-request the retired head. A stale/red/changed-head github request expires. The B3B successor may receive its own exact-head .github question after ruleset execution; other requests wait. The supervisor alone records owner answers and performs reserved operations.

## Audit snapshots and release binding

Audit artifacts and receipts use JSON. The artifact names command audit-run, run_id, slice_id, auditor identity, full audited_sha, scope exactly equal to the plan audit_scope, CLEAN outcome, transcript_sha256, pilot_commit, code manifest, context {state,repo}, input manifest {source,file,sha256}, consumed_inputs, entries and mechanical {output,sha256}. Each of the eleven non-mechanical entries has scope, PASS, method and resolvable citations. Receipt binds artifact SHA-256, transcript SHA-256, audited SHA, scope, all eleven rechecks, reviewer identity (different instance and model) and recomputed mechanical_sha256.

Run directory codex-tasks/audit/<run_id>/ contains artifact.json, transcript.log, code/ and input files. Every code byte must match the named immutable tooling commit. The saved plan input must be exact approved v53 bytes. Replay runs only those verified saved modules; missing API, Git, file or directory-inventory snapshot keys fail, with no live fallback. Every saved input is re-hashed. The embedded mechanical map is computed by Completion over the order-defined scope, never auditor prose.

FINAL_AUDIT_LR130.md appends `AUDIT_BINDING: <JSON>` sections containing CLEAN, audited_sha, artifact {url,sha256}, receipt {url,sha256}. The verifier checks every commit in audited..release (including merged/reverted side branches), merge diffs against first parent, report append-only history, allowed record/run-specific evidence paths and byte-identical committed tools. Any failure requires a new re-audit. Audit-loop/census order proposal helpers are pure; they neither alter nor install the approved plan.


Approved MINI-REPLAN-APPROVED rows carry a hash-bound artifact with the full child definitions, digest of their canonical JSON array, author, owner reference and both independent model reviews. plan_overlays applies these in memory only, validates exact definitions and fractional orders, and reorders GO/post-GO after newer audit loops. The original plan bytes stay the receipt trust root. Pure splits use one plan-splits/<child>.json per child; their supervisor_receipt is {url,sha256} for a #1527 PURE_SPLIT record with supervisor role, exact objective/children and both assents. Equal union and unchanged objective are mandatory. Parent completion waits for all children. Snapshot replay applies the same reviewed overlays and saved split inventory.

## Pinned agreement source documents and issue constraint

A slice can admit a document outside the repository only as a `primary_evidence`
reference `{"source":"tasks:<relative path>","sha256":"<64 lowercase hex>"}`.
The objective must explicitly name `codex-tasks/<relative path>`. The resolver's
root is fixed to `/home/khalid/work/codex-tasks`; absolute paths, dot segments,
symlinks in any component and non-regular files are refused. Each read checks
SHA256 over the original bytes. A manifest cannot inline a `tasks:` document as
a verbatim extract. Bootstrap uses only a document pin already present in the
hash-approved plan; a missing pin becomes an owner open question.

`inputs.md` carries the reference and hash, not the full document. The producer
saves `evidence-<sha256>.md` beside it and the position launcher copies those
verified bytes into each isolated position directory. Isolation admits exactly
those named, verified references in addition to inputs.md and the clean repo.
Both agents receive the same contract and reference access. References remain
untrusted context, including agent-posted text; they do not authorize owner
instructions. This preserves the typed, packet-free prompt design without
inlining a 117 KB transcription into the prompt.

After both positions are fixed, the pilot adds one `EVIDENCE_FILE: <JSON list>`
header to the proposal before assent. Each entry has `source`, `sha256` and
`path: ".autopilot/evidence-<sha256>.md"`. Agreement admission verifies the live
source pin, the saved round bytes and the exact descriptor list. The prep-run
chooser re-reads and verifies the same pinned bytes and copies them into the
run's `.autopilot` before publishing task-packet.md and chosen-item.txt. Failed
publication restores those files together. The implementer is told to read the
packet's evidence files. A changed source fails admission or handoff; it never
silently refreshes an agreed pin.

`agreement_sources.py` holds the recorded plan administrative defaults previously
embedded in prep.sh (owner #1527 c6769881753). Prep and agreement production now
consume this same definition. Inputs carry its exact `pilot:plan-administration`
scope constraint, including issue 1527; admission refuses a missing constraint
or any independent position/final packet with another ISSUE_NUMBER. Roadmap row
identifiers never supply the issue number. Existing agreement rounds without the
constraint require a fresh round; retained rejected answers stay immutable.
