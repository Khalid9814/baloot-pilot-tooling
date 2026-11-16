# Bounded independent completion rollout

Installed plans always require full canonical Completion. Missing/lost/invalid
plan and policy states retain their existing refusal rules. This procedure
only governs the independent fallback when no plan is installed; it does not
authorize a merge, writer, Task GO, model call or deployment.

The shared gate/health reader accepts temporary staging only with an actual
current Owner decision over a canonical proposal. Absent markers, `staged`
strings, caller booleans and copied host records grant no window. Prior
activation is restrictive and cannot silently downgrade to staging. An enforce
marker alone requires Completion but does not prove reviewed activation;
health reports that distinction without changing policy.

## Trusted supervisor context

Use the landed `sup/merge-live-probe.sh --rollout` entry with the current
supervisor Task environment: explicit `TRUSTED_PR_BASE`, `CANDIDATE_SHA`,
`PILOT_SIZE_GIT_ROOT`, `MERGE_PROBE_PR`, `MERGE_PROBE_REPO` and landing context.
The source checkout must be exact/clean, the immutable generation fully
attested, and current PR/main, host/boot/state and independently echoed Owner
chain must agree. Missing context refuses; no candidate-HEAD or historical
base fallback is supplied. The observational probe capability is separate
from canonical repair Task leases and never grants their GO.

Development and source qualification do not run this procedure on production.
Hosted fixtures use private roots and a fake read service. Operational rollout
remains a separately authorized activity under the program tracker.

## Explicit declaration, observation and activation

1. `--rollout proposal staged --issued-at UTC --expires-at UTC` prints a JSON
   object containing the exact canonical proposal string and visible Owner
   question. The positive window is at most24 hours. Save the proposal's UTF-8
   bytes exactly, without adding a newline; a proposal is data, not authority.
2. Obtain an affirmative answer to that exact question through the existing
   verified Owner channel. Retain the real block reference and SHA256 as
   `{"evidence_url":"ledger:...#L...","evidence_sha256":"..."}`. A JSON flag or
   a different question cannot substitute for the real current chain/channel.
3. `--rollout stage --proposal FILE --owner-receipt FILE` reobserves current
   context and Owner authority, then publishes an immutable host-local record
   with a short final CAS. Only this exact PR/head/base/generation/host/window
   can use independent staging. Candidate/Owner gates remain mandatory.
4. `--rollout probe` creates one code-owned,300-second observational Task.
   It copies bounded complete inputs/local objects and runs actual
   producer/DryRun/writer/full Completion through the closed GET transport.
   It prints a nonce and successful receipt digest only after validation.
   Failed, unknown or incomplete execution cannot publish a success. The
   capability is consumed once and revoked; a retained receipt never revives
   the old Task. No agent/model or product checkout execution is admitted.
5. Generate a separate `proposal activate ... --probe-sha256 DIGEST`, then
   obtain its exact current Owner assent. `--rollout activate --proposal FILE
   --owner-receipt FILE --probe-nonce NONCE` verifies that original protected
   receipt/Owner chronology and runs full current Completion under a new Task.
   A bounded historical observation is evidence only. Source, PR, Owner or
   expiry drift before selection refuses. All required artifact members and
   complete current input inventories remain mandatory.
6. Activation writes restrictive history/enforcement before the atomic current
   pointer. Interruption cannot create a staged exemption. A retry revalidates
   current authority; a known selected replay verifies its complete retained
   inputs and does not launch another probe. Lost/corrupt selection or proof
   never removes prior enforcement. `--rollout status` observes the shared
   policy; it does not stage, probe or activate anything.

Records stay under hidden `.merge-rollout`/`.merge-probe-runs` host custody and
are not worker transfer authority. The source checkers, original extraction
history, isolation profiles and vendor provenance remain unchanged in purpose.
The trusted Python refusal/transport layer is not an OS sandbox; the existing
qualified runtime boundaries remain required.
