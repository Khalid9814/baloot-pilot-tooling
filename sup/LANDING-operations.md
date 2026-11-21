# Sandbox, sync and recovery contracts

Continue from [verified pilot generations](LANDING.md). The retained round notes
describe their original qualification context; requalify each new candidate in
the approved environment before applying operating procedures.

## Owner sandbox and launcher capability contract (round 5)

The owner entry always makes `/` read-only (including home), except `/dev`,
`/proc`, `/sys`, its writable runtime root, physical tools root, and declared
runtime overlays. `/tmp` and `/var/tmp` are private writable tmpfs mounts.
The deployment retained at `AP3_DEPLOYMENT` is read-only in this entry; receipts,
source generations and the host pointer cannot be changed through that alias.
`NoNewPrivileges=yes` and `UMask=0077` stay in the unit. Generation receipt,
tooling-ref, source inventory and alias verification still precede execution;
the existing pointer mask/read-only generation mount still pins every helper.
There is no option or environment switch to disable the owner sandbox.

This replaces the owner unit's systemd `PrivateTmp`, `ProtectSystem`, `ProtectHome` and `ReadWritePaths` with equivalent
filesystem protection in the same bubblewrap setup that enforces the generation. Those four settings each cause a user
manager to attempt an implicit user namespace before ExecStart; `NoNewPrivileges` alone does not. Ubuntu's
unprivileged-userns AppArmor policy can then restrict the launcher's namespace capabilities. Ordinary nested bwrap tests
already run within bwrap's authorized profile and do not model that transition. Do not restore systemd filesystem
sandbox directives alongside this backend. No sysctl, AppArmor profile, setuid permission or host policy is changed.

Documentation receipt (consulted 2026-11-13):
[current systemd.exec](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html),
[installed-version systemd.exec](https://www.freedesktop.org/software/systemd/man/255/systemd.exec.html),
[v255 exec_context_need_user_namespace](https://github.com/systemd/systemd/blob/v255/src/core/exec-invoke.c#L3477),
[current bubblewrap manual](https://github.com/containers/bubblewrap/blob/main/bwrap.xml),
[installed-version bubblewrap manual](https://github.com/containers/bubblewrap/blob/v0.9.0/bwrap.xml),
and [AppArmor's systemd/userns report](https://gitlab.com/apparmor/apparmor/-/issues/585).
Systemd 255.4 and bubblewrap 0.9.0 are installed. The host profile
`/etc/apparmor.d/unprivileged_userns` denies capabilities and profile changes;
explicitly entering that profile reproduces the exact bwrap namespace error.
The original smoke did not capture the kernel AppArmor audit; the profile
transition in that invocation is an inference from these facts, to be checked
by the supervisor's real-manager rerun.

`check_unit_launchers` runs before qualification executes any candidate imports
or gates; standalone E2E and the full selftest enforce it too. It checks all eight
direct ExecStart paths/entries and conservatively refuses unreviewed Service
directives, including implicit userns, namespace/seccomp/capability restrictions,
and extra Exec commands. The INI subset uses stdlib configparser, retaining
repeated Service sections and refusing ambiguous/unsupported syntax. This is a
review boundary rather than a general systemd interpreter. Supporting additional
directives requires reviewing and testing the backend's capability needs. The
bootstrap inventory also rejects conflicting base-unit and drop-in properties.

The smoke copies every reviewed Service property except restart policy (the
probe must terminate), translates paths once, and preserves the real ExecStart
executable, flags and entry arguments, including `poll` and the prep instance.
Only private fixture root arguments and inert entry bodies are substituted.
Hermetic tests inject incompatible properties into every unit, require refusal
before gate execution, probe read-only home/system/deployment custody, private
temp directories and all runtime writes, and reject moved tooling/tampered
receipts through the hardened owner entry. The supervisor must still obtain
eight passing real-manager launcher results before installation or resume.
# Round 6: sync and outside-namespace callers

Bootstrap aliases route execution; they are not wire code. The old packer's only
symlink in the real live inventory was `codex-tasks/heavy.sh`, targeting
`/home/khalid/work/ap3-landed/current/codex-tasks/heavy.sh`. Directory aliases were
traversed as roots. `code_generation` now reads the attested immutable generation,
excludes the shared runtime contract and emits qualified regular bytes/modes with
the receipt commit. All qualified companions cross the wire. Assembly, source
identity, packer and materializer share the same identity. Worker runtime links
point to worker custody; worker prep/governor drop-ins enter the materialized root.

Reviewed companion overrides are `sup/cmdlink-worker.sh` and
`sup/tests/companion_gate_speed.py`. `copy_candidate` overlays them onto the frozen
companion snapshot before hashing/qualification. Never edit live companion aliases.
Worker cmdlink's existing self-update obtains the new script after activation.

`sup/sync_dispatch.py` is the SSH sync entry. It re-enters `run-landed.py` before
packing, state snapshot/receive, exact export, capacity observation, receipt saving,
host-dependency publication, worker-log publication or heartbeat publication. It
admits reviewed operations and treats incoming results/status as data. Standalone
gate-speed observations use physical runtime custody after bootstrap, or inherited
BALOOT_STATE. Conductor/localci/heavy have no other direct pilot-state writers in
the source inventory.

Every production top-level pilot/sup Python/shell CLI is declared in
`sup/tests/runtime-entry-inventory.json`. Direct generation execution re-enters the
launcher; imports and sourced libraries inherit the caller namespace. Mechanical
prologues cover read-only helpers too. E2E refuses undeclared scripts and removed
fences. add-lesson refuses in landed code: lessons are qualified source and must
be edited in a candidate and landed. Landing/check/test infrastructure is explicitly
excepted because it attests or builds disposable candidate fixtures itself.

Run the supervisor smoke before landing (no network or worker mutation):

```sh
python3 -B sup/tests/sync_landing_smoke.py --evidence /absolute/private/evidence
```

It uses the real bootstrap exchange, all aliases and runtime binds, outside-
namespace dispatcher, cmdlink tar packer, installer/materializer and result writer.
It checks every wire byte/type against the qualified inventory, worker identity,
runtime links and runtime receipt. E2E's two-host-sync runs the same smoke before
its existing decision/lease handoffs, so qualification refuses broken sync before
activation. The real eight-unit systemd smoke remains an additional supervisor check.

Normal non-bootstrap landing verifies the current receipt/aliases, qualifies, activates and queues sync. It accepts
either one fresh successful worker output matching the qualified wire identity and identical runtime receipt, or
`expected-quarantine`: `sync_result.expected_quarantine()` permits this only for the exact `evidence-<PR>.md` and
`.identity.json` pair pinned by a central owner hold, with the expected worker and central hashes acknowledged by the
peer. It is a verified transport result, not authority convergence (`sync_result.transported()`); exact PR consumers
still require status `ok`. `sync_result.validate_central_exception()` rechecks the hold, active quarantine, canonical
bytes and absence of any additional unresolved names. The explicit act of creating a non-empty
`ESCALATE-<PR>.owner-hold` is the approval for this exception: `state_generation.custody()` pins its content hash, so
an empty file grants nothing and a later edit revokes the approval (`validate_central_exception()` compares the pin).
PR #1726 is instead covered by the source-pinned `retained_owner_hold()`, used on khalidWorks only when no non-empty
hold file exists (`state_generation.custody()`).

The CRIT conditions include live custody (`state_generation.custody()`), a missing or edited owner-hold pin, changed
central bytes, a missing peer acknowledgement for either pinned evidence member, and any other outstanding deferred or
quarantined name (`sync_result.expected_quarantine()` and `validate_central_exception()`). Those functions check the
hold hash and active quarantine, compare canonical central hashes, require peer expected/installed hash entries, and
require the complete unresolved/deferred-name set to equal the pinned evidence pair. Custody is live
(`hold_blocked` in `state_generation.custody()`) whenever `claimlock-<PR>/holder` or `working-<PR>` exists, whether
or not the marker is well formed; a malformed claim is not a separate cause, it only leaves the claim identity
unrecorded. For each CRIT, keep sync fenced; resolve the live claim/working marker or reconcile the additional
authority drift, then rerun the same committed candidate with `--retry-sync` (or supersede with a newer candidate via
`--supersede-sync`). A plain `--dry-run` refuses while `sync-required.json` is outstanding
(`landing.py`: "dry-run cannot reconcile it").

Landing waits up to 240 seconds (`--sync-timeout`) for the accepted result. Read its status and result from
`deployment/sync-queue/<identity>.json`, written by `wait_sync()` in `sup/landing_parts/activation.py`; the runtime
copy is `deployment/runtime/baloot-state/sync-result.json`, which `wait_sync()` compares with the queued output.
Only then does it print LANDED.
Failure/timeout reports CRIT and retains
`sync-required.json`; check-live and pilot entries refuse while sync dispatch remains usable. This is separate from the
activation journal so sync can run. Rerun the same committed candidate with `--retry-sync` to retain old output under
sync-queue and verify a fresh attempt. Crash recovery retains this requirement. The library activate primitive only
queues unless require_sync is requested; the public landing CLI always requests and verifies it.

Round-7 STATE contract and failed-sync recovery
----------------------------------------------

STATE evidence quarantine is a successful partial reconciliation. A held PR with
unresolved custody/head/run binding keeps its canonical evidence and sidecar on
each host, preserves both versions in `.state-conflicts`, writes a quarantined
`ALERTS-state-evidence-<pr>.json`, and lists the pair in the transfer receipt's
`deferred` set. Unrelated records still transfer both ways. It does not release an
owner hold. Invalid bytes, unsafe destinations, revision races and failed backup
writes remain fatal. The production sync smoke now invokes real `ap3_state_sync`
(snapshot/baseline/exchange/install/receive), in addition to code and result steps,
with #1726 held evidence and unrelated traffic in both directions.

Central `baloot-autopilot3` is a legitimate symlink through pinned `current`.
STATE resolves that root only after checking directory identity against the
launcher's BALOOT_STATE and AP3_DEPLOYMENT/runtime/baloot-state. Snapshots then
find producer receipts in runtime/baloot-runs. On sknana, cmdlink passes physical
host custody while its materialized helper lives under `.ap3-generations` and
its baloot-state/baloot-runs links point to that custody. Every destination and
backup member below the chosen state root still refuses symlinks, including links
back inside state. An unbound state-root symlink refuses; routing never grants
permission to follow arbitrary member links or escape the reviewed runtime.

If a bug in the active generation prevents sync, the supervisor can land a
reviewed fix while the pilot remains fenced. Use a clean, committed newer
candidate and the EXACT generation from `sync-required.json`:

```sh
bash sup/land.sh --dry-run --tools-root /home/khalid/work/codex-tasks \
  --supersede-sync 57cbd72fe1c5c44d1045be0ab73c25a6bb6aa1eb6a005bdfc414444b9267851b \
  --evidence /absolute/fresh/dryrun /home/khalid/work/repair12-wt
bash sup/land.sh --tools-root /home/khalid/work/codex-tasks \
  --supersede-sync 57cbd72fe1c5c44d1045be0ab73c25a6bb6aa1eb6a005bdfc414444b9267851b \
  --evidence /absolute/fresh/landing /home/khalid/work/repair12-wt
```

This is a supervisor operation, like activation and prepare-bootstrap --apply;
it is never an automatic worker or pilot recovery. No daemon privilege boundary
is claimed for the same-UID CLI. It requires an outstanding requirement matching
the active tooling commit and generation, fast-forward history, both full gates,
unchanged candidate/companions/ref and unchanged requirement. Dry-run performs the
same qualification and changes no deployment state. Do not delete the fence.
Wrong IDs, same-commit supersession, or mixing retry/bootstrap/migration options
refuse. Without this explicit option, a newer landing still refuses.

The live recovery for PR #1726 has not run. A `--dry-run --supersede-sync` run
proves qualification only (`ACCEPT dry-run`); it never queues or waits for sync, so
it cannot show the quarantine outcome. Retain that dry-run evidence, then verify the
outcome of the real `--supersede-sync` landing's sync wait: the expected result is
`expected-quarantine`, with only `evidence-1726.md` and
`evidence-1726.md.identity.json` deferred. If any pinned input changed since the
retained diagnosis, sync remains fenced; that is the correct fail-closed result
(`sync_result.expected_quarantine()` and `validate_central_exception()`). The
`retained_owner_hold()` pins in `state_generation.py` have no sunset: delete them
only once #1726 is released. Do not remove them as part of this documentation
change.

Until activation, the old requirement stays intact. Activation journals the old requirement, retains it in the new
receipt and a `sync-queue/*-superseded-by-*.json` record, and atomically replaces the fence with the new requirement
before CAS. Old output and receipt remain retained. A crash before CAS restores the old requirement; a crash after CAS
recovers the new activation with its fence intact. Only verified new worker output plus its identical runtime receipt,
or a verified `expected-quarantine` result, clears it. Failure leaves the new generation fenced; `--retry-sync` then retries that new commit. Pending activation
journals must be reconciled for their original candidate before superseding an outstanding sync.

Result clocks allow 120 seconds of skew (age -120 through 720 seconds, retaining
the nominal 600-second freshness window). Landing does not compare worker
`observed` with supervisor `queued_at`: the generation-specific output and
retry's archived/removed prior output provide delivery freshness, and matching
runtime custody remains required. Out-of-window, mismatched, failed, duplicate
or missing results still refuse. The first worker iteration after activation
can still use the old cmdlink script before self-update; if it fails, keep the
fence and use `--retry-sync` on the same newly landed commit.

## Batch 1 unit 2 resume notes

Agreement production accepts both missing TO_WRITE/WRITE and existing AGREEMENT requests through one eligibility
contract. Before debate or owner notification, producer/remedy refresh generated input manifests against the pinned
adopted plan, current measured base and verified owner evidence. Version 2 provenance under
`agreement-inputs/.history/<slice>/` separates generated projections from retained additions; original manifest bytes
are retained by SHA-256 before replacement. The exact retired acceptance question is removed, and verified legacy
replies remain owner instructions. Authority/source mismatches remain blocking and must be reconciled through their
original channels; migration grants no authority. No operator should hand-install the scratch regenerated manifests. The
refresh lock `.<slice>.refresh.lock` and `.history/` are runtime custody inside `agreement-inputs/`; retain them with
the manifests, outside qualified source generations. A failed refresh blocks that slice and is reported while later
eligible slices can continue.

## Batch 1 unit 3 resume notes

Deleted-FD strace records are parsed with the installed `pyparsing` library;
resolved-path authorization and complete trace/child/seal checks still apply.
Rejected historical positions remain rejected; collect fresh eligible evidence.
Modern integration resolves the effective plan and replays its exact debate
slice with current owner authority; genuine no-debate agreements retain replay.

EXISTING_NEEDS_AMEND now requires a plan-bound debate, retained candidate and
fresh exact-byte assents, including when agreement policy is otherwise absent.
`AMENDED_FOR_PLAN` alone grants nothing; AMEND runs the agreement producer.
MATERIALIZE, REMEASURE, PLAN_FIX and existing invalid WRITE packets create
`plan-remedy-waits/<slice>.json` with supervisor ownership and completion criteria.
The supervisor retains original evidence and resolves the stated condition,
then reruns the chooser; these diagnostics never grant execution authority.
They are retained historical waits and do not override newer chooser results.

On resume, plain EXPECTED_FILES must be an exact path or JSON path list (the
canonical legacy bold header is accepted). Prose alternatives and space-separated
lists are intentionally quarantined. Publish an authorized exact scope and run
a new dry-run. Historical marker-only packet-ok files are intentionally refused;
run a fresh packet dry-run or record explicit supervisor acceptance before
admission. A central retry envelope keeps its receipt bound to original packet
bytes while effective prerequisite checks use the verified added metadata.

## Batch 1 unit 4 recovery notes

The isolation grammar requires distro package `python3-pyparsing` (qualified with 3.1.1); selftest checks the import
explicitly before its historical cases. Initial plan PR jobs retain `baloot-state/initial-publications/<slice>.json` and
the original task lease/run until PR/head reconciliation and lock binding finish. Do not remove these records or their
retained runs during cleanup. The original prep slot resumes its job through current authority, agreement, scope and
normal commit/gate/push checks; unrelated tasks receive no shared roadmap patch. Agreement finalization reuses validated
exact outputs and assents. Comment allocation has a retained unique operation marker and paginated reconciliation;
uncertain PATCH responses require exact readback. Never manually rename a partial round to force new positions or a
second comment. Historical rejected artifacts remain retained. Owner decisions continue through the documented chained
channel. Remedy infrastructure failures and abandoned intents get at most three attempts per semantic input/executing
generation, with 60/120-second minimum retry delays. Semantic refusals, completed sends and real disputes stay fenced. A
repaired qualified generation renews only the infrastructure budget; unrelated ledger traffic changes no retry identity.
Legacy receipts remain retained; the new identity starts one bounded budget without rewriting historical records.

Round 2: initial publication attempts are durable before the first commit/gate executor, capped at three, with
60/120-second backoff after failed attempts. Interrupted attempts consume the same budget. Incomplete publication
returns nonzero and writes `ESCALATE-initial-<task>.json` with stage, attempt, retained run and retry time; exhaustion
and authority/custody refusal become terminal-held. Malformed job bytes are quarantined in a held envelope;
uninspectable/nonregular paths are retained with a per-path alert. Other jobs and ordinary prep work continue; held work
remains protected from cleanup. A successful handoff retires its active retry alert. Do not reset counters or edit held
jobs to bypass review. Older jobs missing admission epoch/context are held rather than guessing a proof. `LA_EPOCH` and
`LA_ARCH` are now included in the durable fixed recovery fields. Initial admission comments reconcile a stable task/hash
marker and exact body before posting, including lost responses. Closed/merged branch PRs are held with an alert.
Non-plan unqueued commit failures retain a task-labelled patch and ESCALATE instead of producing the unused shared
roadmap patch. Remedy budget exhaustion also writes a per-slice/remedy ESCALATE record.

## Generation identity format 2 (F09)

New materializations bind the source bytes and modes, deterministic host path rewrites,
installed tree, and runtime aliases to the generation identity. The current pointer
also pins the immutable manifest bytes. Mutable version 1 generations are refused;
run a fresh source sync/materialization to produce a format 2 generation before
starting a worker. Existing generation directories remain intact for investigation;
no legacy directory is resealed or overwritten. This source repair does not qualify
a deployment or authorize resuming the paused pilot.
OWNER-ONLY: After manually creating, replacing, or deleting any PATTERN decision
file, run `decision_inventory.py publish-current <state>`; do not edit
`decision-inventory.json` by hand. The command obtains the decision mutex.
