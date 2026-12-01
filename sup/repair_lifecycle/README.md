# Central repair accounting and immutable checkpoints

The existing `pr_lifecycle.py`/claim mutex RPC owns repair allowance. A worker
replica, `fixcount`, an epoch, a file timestamp, and a model verdict grant no
allowance. `fixcount` remains a central-derived diagnostic projection. Sync can
pull it, never use a worker copy to change the central charge history.

An unadopted numeric counter disagreement remains a conflict on both replicas;
neither the larger value nor an exact-PR refresh silently resolves it. A central
projection requires the actual ready accounting record and its derived ledger
count. Replacing different worker bytes also requires either a retained matching
ledger prefix or reviewed adoption covering those exact bytes. Credit-backed
decreases require the retained exact credit proof. Losing bytes remain retained.
The public PR-scoped projection travels only from central to worker; local prior
receipts never travel as authority. Worker upload and dispatcher entry points
cannot select the central-pull role or publish counter/ledger/proof grants.

A repair claim reserves one immutable attempt before the first writer effect.
Subsequent implementation/conflict/selfcheck/gate writers are bounded numbered
steps of that attempt. Replaying a step returns observation, not launch
permission. Missing responses/completion remain charged. Admission, independent
review, gate-only verification, transport recovery and metadata actions do not
reserve additional writer attempts. Completing the original process lease is
idempotent and does not unlock another launch in that claim.

Guidance is captured once by the supervisor. The exact captured bytes enter the
input hashed by reservation; the writer consumes that input through an unlinked
read-only descriptor. Central current guidance must match the delivered capture
before reservation and each step. A late sync update cannot be marked consumed
without reaching that input. Clock changes never consume guidance or add rounds.

A completed writer can have a failed result: an environment check or subsequent
gate failure does not itself mean an unknown writer effect. A nonzero writer
requires a run-matching, complete launcher receipt and retained artifact hashes;
a banner or timeout is insufficient. Truly interrupted/unobserved effects remain
charged and cannot be credited by an operator reason or proof hash alone. No
automatic refund or invented historical completion is supported.

## Fresh creation, adoption and credit

Normal new PR publication calls the central creator after the existing packet,
body/provenance, author-check and final-push gates. The creator verifies current
task generation, packet and process custody; records a durable nonce-bound
intent; owns the actual `gh pr create`; and captures its successful response and
exact current PR identity. It then initializes zero under the PR claim only when
no prior accounting/history exists. There is no global claim mutex held across
network calls. A known receipt replays without another POST or resetting later
attempts. Unknown/lost creation responses without that receipt are held; branch
lookup alone cannot initialize zero. This does not claim to close the separate
legacy initial-publication/terminal-custody issue.

After creation releases its bootstrap claim, the size-checkpoint or prepared
disposition acquires its own exact negotiated repair lease. Its scoped PR context
reaches prepared-path publication without changing existing repair selection or
the earlier admission path. The disposition releases only its own generation,
propagates checkpoint, required-label and release failures. Metadata and review
alone reserve no writer round. Actual post-create repair writers capture guidance
and reserve/step centrally, then complete under the same lease before its release;
unknown effects remain charged. The ordinary initial failed gate still stops
before creating a PR.

Initial pushes bind the previously tracked published branch head and declare the
new local head as their result. Missing, detached or foreign upstreams refuse.
Metadata retains its local-head fence: the separate A2-02 ordering gap can still
hold an author body update for unpublished H2 while the PR has H1. This correction
does not claim that a successful push primitive completes that entire journey.
A review BLOCK on the exact published head can hand off to needs-fix; unpublished
writer work retains initial custody.

Creation intents live in the central-only `pr-creations/<task>-<generation>.json`
family. State exchange excludes this family in both directions, including forged
incoming manifests; it changes neither global transfer revision nor unrelated PR
release revision. The existing PR lifecycle retains the creation receipt reference.
The creation entry keeps the existing explicit live-write opt-in, metadata-only
call accounting and fixed owned-cache invalidation; it never logs title/body.
Bounded provider failures retain unknown custody and clean up the owned process
group, including a child holding pipes after the leader exits.

Existing or unresolved legacy PRs require explicit reviewed adoption, including zero/absent legacy
counters. Zero is not evidence that previous writers never ran. The trusted host
maintenance CLI takes a bounded regular proof file and its SHA256, then uses the
existing central claim/lease boundary. This is the existing trusted host operator
boundary, not a new OS capability between trusted host processes. Model children
cannot turn JSON or a purpose string into supervisor authority.

`pr_lifecycle.py --maintenance STATE PR adopt PROOF SHA` accepts a
`repair-maintenance/v1` proof for `Khalid9814/baloot-platform`, operation `adopt`,
exact PR, nonempty reason and captured source-digest map, `unknown:false`, a
reviewed baseline and exact current `legacy_inventory`. The baseline cannot
discard the observed counter. Adoption records the baseline as a baseline, never
as fabricated attempt history. If prior consumption is unknown, leave adoption
blocked until reviewed authoritative evidence resolves it. This change does not
perform or claim any live migration.

`env-credit.sh PR PROOF SHA` accepts operation `credit` with sorted exact completed
attempt IDs and current checkpoint. It refuses stopped custody, current denial,
foreign process identity, duplicate credit, unknown/interrupted effects, and
pending Owner-consumption intents. It retains the proof and credit atomically,
preserves the existing primary evidence bytes, and requires a fresh bound gate
producer run before another writer. Replaying the same credit is an observation.
Current-head observation occurs outside the global claim mutex; a code-owned
observation older than two seconds at locked validation refuses and retains the
hold for a fresh retry. Locked lease/Owner/primary checks remain required. This
bounds lock-wait staleness without claiming atomicity with external GitHub writes.

## Checkpoints and continued authority

Exhaustion, size, repeated no-change and re-gate causes enter the same central
stopped checkpoint. Identity binds cause, input and immutable attempt boundary;
question identity excludes epochs and clocks. No-change charging and its stopped
checkpoint commit together. A genuine new open policy incident is captured as a
new typed checkpoint with original bytes, predecessor and prior grant retained.
It does not rewrite that policy, grant scope, or erase spent attempts. An exact
new chained Owner decision is necessary; a metadata retry, handled rename, or
same authorized checkpoint does not recreate a marker or repeat the question.
New incident inventories exclude handled archives. Compatibility with an older
legacy grant accepts only its exact retained full-inventory digest; it does not
rewrite the grant, accept a clock change, or relax typed checkpoint identity.

Continuation allowance is measured after its immutable attempt boundary.
Crediting earlier attempts cannot mint new continued allowance. Owner consumption
and release intents keep their existing exact old/target and incident checks;
accounting cannot mutate a pending consumption transaction. Worker marker
projection uses the central receipt and refuses unrelated local bytes.

Hosted tests cover real central APIs, chained Owner decisions, two-host delayed
replicas, projection crashes, replay, later denial, input drift and receipt-backed
failed-environment credit followed by a new gate. They are synthetic fixtures,
not evidence of historical production adoption or a live pilot run.


## Mixed-version workers

Prep, metadata review, creation and maintenance use the leased claim protocol. Publisher compatibility requires the
active lease token; generation-only publication is refused. The central
claim stores the protocol together with the exact host/process-start/generation
identity. A legacy `claim` cannot acquire an adopted or fresh accounted PR;
leased check/publication and round RPCs reject absent or foreign-generation
protocol records. This is compatibility negotiation, not permission to launch,
spend, or bypass current Owner authority. Metadata/recovery remains uncharged,
and the last reserved writer can still publish. Existing live/unknown legacy
custody must drain before explicit adoption; a code upgrade never resets it.
Fresh creation uses the negotiated claim before initialization. Cloud review's
original extraction certificate and bytes remain retained separately from its
one-line protocol caller revision.

Merge-slot model work is independent review, not a second repair-budget owner.
Both assessment and thread review now request `prep-review` with the read-only
sandbox. The baloot launcher rejects omitted/writable/unsupported modes before
launch; it never grants a free substantive writer. The retained `review_fix`
function refuses with `central-prep-required` before reading Git, routing evidence,
or touching any local counter, model, commit, or push. It has no proven immutable
judged-head receipt; a later HEAD cannot authenticate an earlier review file.
No current automatic caller of that legacy helper was found. This is an explicit
fail-closed compatibility boundary, not evidence of an observed live repair. A failed
thread review produces no disposition, and thread evidence is bound to the head
actually reviewed. Deterministic merge integration remains recovery, not an
extra model repair attempt. This change adds no Task journal or Owner authority.
