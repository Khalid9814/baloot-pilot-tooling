# Supervisor read-only probe task custody

`publish_task()` is a real producer/consumer dependency for the reviewed probe
wrapper. It has no CLI arguments, does not ask the Owner a new question and does
not activate or stage enforcement. No current gate, scheduler, model or agent
launcher imports it. `Task.check()` is repeatable; `Task.consume()` may transition
issued -> executing once. Checking the same task before/after preflight neither
starts another probe nor resets its lifetime. A5-15 remains open until the actual
GET-only/DryRun/receipt and gate/health deliveries are reviewed and qualified.

The trusted entry is code running from the current landed supervisor generation.
`entry_context()` locates that generation from its own module path and verifies
the complete landing receipt, including source manifest, checks, E2E policy,
pending/sync refusal and immutable member identity. `current` mount aliases use
samefile identity against the fully verified generation, not string identity or
an asserted `reviewed` flag. There is no constructor that turns arbitrary JSON
or a boolean into authority.

The new verifier calls retain every full landing check and validate each recorded
companion alias as a symlink to the exact mounted generation directory by samefile.
The retained deployment and the launcher's pinned current mount have different
path strings for the same objects. Alias checks are not skipped: missing,
non-symlink or wrong-object aliases refuse, and receipt/current are checked again.
The shared landing verifier and the launcher/mount policy remain unchanged.

Required supervisor/CI task environment:

- `CANDIDATE_SHA`: exact **tooling source commit**, never the product PR head.
- `TRUSTED_PR_BASE`: distinct explicit task-specific trusted tooling base.
- `PILOT_SIZE_GIT_ROOT`: clean source Git checkout at that tooling commit.
- `MERGE_PROBE_PR`: exact positive product PR number.
- `MERGE_PROBE_REPO`: explicit absolute product checkout.

The base has no CLI override, HEAD fallback, landed.previous fallback or historical
qualification default. Source ancestry is checked using the existing guarded Git
boundary with optional index writes disabled. Environment is read again on each
consume/check. It must be supplied by the reviewed trusted supervisor/CI caller;
the shape or spelling of environment variables is not itself authority.

Source custody also derives runtime state and physical task root from the landed
deployment/companion receipt. Owner chain/checkpoint paths are exact, not ambient
Owner overrides. Actual GET responses supply product head/main; current full
Owner chain/checkpoint, host/boot, runtime state and product checkout inode
identities are observed. Owner checkpoint is context, not a new read permission.
Existing staged and activation grants continue to require their exact current
Owner assent. Activation must bind the actual probe produced later; these task
descriptors cannot be parsed as those proposals.

The factory acquires a physical nonsymlink regular mutex in the supervisor runtime
state, generates a fresh random nonce and records its actual PID/start/boot. It
publishes canonical metadata into a sealed CLOEXEC memfd and binds that descriptor's
device/inode, digest and nonce in the protected held lease. New bounds are explicit
implementation choices: a five-minute task lifetime and a 16 KiB metadata envelope
(not a proof/log cap). They are not invented historical repair12 requirements.

The consumer checks all seals, exact live descriptor/lease inodes, held lock,
producer identity/liveness and direct delegation, nonce, current task environment,
expiry and freshly verified source/Owner/head observations. Merely copying JSON,
creating another correctly sealed memfd, releasing/replacing the mutex, replaying
a consumed request or changing the source cannot create a valid capability. Normal
Consumption also reserves the nonce through a durable O_EXCL member; inherited
flock descriptions alone do not serialize two sibling consumers. A crash during
that reservation keeps it consumed, never licenses a repeated probe on the nonce.
Normal exit marks the lease revoked and unlocks the shared description even if a child
retains duplicate descriptors; parent death/expiry also refuses.

Why this is a host boundary rather than a self-label: the existing agent isolation
mount table includes its task checkout and declared tools, not this host deployment,
Owner files or supervisor runtime lease. `--unshare-all` also gives the agent a
private PID namespace. An agent can copy bytes/environment into its own filesystem;
the real host consumer still reads its own attested source and protected lease and
will reject that copied descriptor/inode. No production mount, profile, security
setting or model pass_fds changes here. Both descriptors are noninheritable; only
the forthcoming trusted preflight child may receive them explicitly. No generic
descriptor-forwarding CLI or run-landed forwarding change is introduced.

Hosted private fixtures retain the existing real Owner chain and source/Git/landing
verifiers. Qualification receipts and module locations are explicitly synthetic
fixtures; no actual host qualification is claimed from them. Tests cover a real
published/consumed capability including direct child delegation, repeatable current
checks, revocation, independent sealed-FD rejection, copied env/source refusal,
parent death/expiry, source/Owner/head drift, FIFO/symlink lease refusal, absent
inheritance in an ordinary child and the existing declared agent surface. No tests
or runtime/probe/model calls are run locally.

Next dependency: the reviewed wrapper must consume this capability once, establish
actual GET-only external transport and disposable clone/tasks/state, run the full
producer -> DryRun -> merge CLI -> Completion.merge_ready path, recheck the same
capability before/after, and publish a bound complete receipt with retained failure
evidence. Receipt verification must revalidate current source/Owner context and
actual effects, not trust stdout/status booleans. Only a subsequent reviewed
activation request may name that receipt digest. Current merge_probe.copy_state
also needs a connected fixture for the future Scope artifact stores before wiring.
