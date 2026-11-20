# Verified pilot generations

Edits belong in a candidate worktree. The supervisor commits the intended range;
`land.sh` refuses dirty, ignored, staged or untracked candidate files and refuses
non-fast-forward promotion. Implementers never run a real landing.

```sh
env -u GIT_DIR -u GIT_WORK_TREE \
  TRUSTED_PR_BASE=<reviewed-full-parent-commit> \
  PILOT_TREE=/path/to/candidate PILOT_TEST_TOOLS_ROOT=/path/to/companions \
  PILOT_TEST_LOG_DIR=/path/to/evidence bash /path/to/candidate/sup/selftest.sh

env -u GIT_DIR -u GIT_WORK_TREE \
  PILOT_TEST_TOOLS_ROOT=/path/to/companions PILOT_TEST_LOG_DIR=/path/to/evidence \
  bash /path/to/candidate/sup/tests/e2e/run.sh /path/to/candidate

bash sup/land.sh --dry-run --tools-root /path/to/companions /path/to/clean-candidate
```

## State contract: central replicas

`state_generation.central_replica()` classifies central guidance, lifecycle,
counter-projection and claim-fairness records as replicas. This is safe because
`exchange()` excludes these names from worker pushes; a worker-local rename is
replaced by the next central pull. When `install()` replaces such a record, it
first preserves the losing bytes under `.state-conflicts/` and writes an
`ALERTS-state-record-*.json` alert (`STATE-AUTHORITY resolved`). A worker must not treat a local rename
as a central state change.

Selftest requires `TRUSTED_PR_BASE` in every context: direct runs, landing, CI prepare and
nested/isolated subprocesses. This is the full parent commit selected by the trusted supervisor/CI,
never inferred from candidate HEAD or a fallback. The isolation wrapper inherits it. A fixture that
replaces the environment must explicitly supply its own policy-bearing parent through this same
variable; `sup/tests/support/size_policy.py` constructs disposable Git-backed test parents. Missing
input refuses before tests or state writes. For a Git-free assembly also set `PILOT_SIZE_GIT_ROOT`
to its source checkout; candidate bytes still come from `PILOT_TREE`. b4-u3 round 8 supplies these
inputs automatically in landing.py and CI prepare. Until that dependency lands, the operator must
export them before either caller, and preserve them in any environment it constructs.

S1 is the one PR that introduces `sup/checks/size-debt.json`. Its reviewed main parent
`45b782d09210287ecf4bf3f89557f3ad2ece682e` has no policy. After review and commit, the supervisor's
exact bootstrap dry-run command is (with the three provisioned `PILOT_CODEX_INSTALL`,
`PILOT_TEST_HOST_HOME` and `PILOT_TEST_HOST_CONFIG` inputs already exported):

```sh
env -u GIT_DIR -u GIT_WORK_TREE PYTHONDONTWRITEBYTECODE=1 \
  TRUSTED_PR_BASE=45b782d09210287ecf4bf3f89557f3ad2ece682e \
  PILOT_SIZE_GIT_ROOT=/home/khalid/work/repair12-wt \
  PILOT_SIZE_BOOTSTRAP_MIGRATION=1 \
  bash /home/khalid/work/repair12-wt/sup/land.sh --dry-run \
  --tools-root /home/khalid/work/codex-tasks \
  --evidence /home/khalid/work/codex-tasks/repair12/split/s1r2-supervisor-dryrun \
  /home/khalid/work/repair12-wt
```

For the approved landing use the same environment and command without `--dry-run` and with a fresh
evidence directory. This size-policy migration is separate from landing's deployment `--bootstrap`
option. Selftest translates the explicit `PILOT_SIZE_BOOTSTRAP_MIGRATION=1` switch into guard
`--migration`; the guard requires an explicit `--base` too. Only that exact pre-policy main commit
and the original inventory anchor `0c06debbdf31e8d3bd2101eaeb433303917978d8` are accepted in
migration mode, and a policy-bearing base refuses migration. All original blob/count validation,
size ceilings and retired-debt checks remain enforced. The environment switch alone cannot disable
the ratchet for ordinary PRs: `--migration` with any other trusted parent fails. The trusted
supervisor/CI must control the parent as well; replacing both inputs with a historical base is not a
supported qualification. After S1 merges, unset the switch and always supply the current reviewed
parent carrying policy. Never reuse the bootstrap parent.

The full selftest retains its historical red/green assertions using deterministic
REST fixtures and runs the entire unittest discovery. It is an offline gate, not
an attestation of today's GitHub state. It needs no operator credentials. The
filesystem sandbox gives every child private HOME, state, tmp and bytecode roots;
only installed Codex executable metadata is mounted read-only, alongside synthetic
login files. Network-dependent deployment canaries remain separate observations.
The two retained investigation trace cases use checksum-pinned archives under
`sup/tests/fixtures/retained-isolation`, extracted into private temporary roots;
they no longer discover or read installed pilot state. Their original rederivation,
stale-receipt and immutability assertions all remain mandatory.
E2E additionally inherits a kernel seccomp socket denial (network namespaces are
unavailable on this host). Unknown GitHub, service, SSH and model operations refuse.

`land.sh` assembles all tracked pilot files and companion source/data directories, writes source identity metadata for
Git-free frozen evidence producers (including installed read-only modes), checks Python import closure, imports the
staged gate and binds the changed speed APIs, then runs both gates against that assembly. Both before/after manifests
must match. Source and companion changes during qualification refuse promotion. Every landing entrypoint suppresses
Python bytecode writes, including sibling imports; qualification itself must leave the candidate clean. Every E2E seam
is mandatory; the expected-defect ceiling is bound to tooling's reviewed allowlist. Batch 0 bootstraps exactly A6-01,
A6-02, A5-01 and A6-03. Later batches must repair these seams and remove their entries; new exceptions refuse landing.
Expected failures are precise consumer replays, never catches of arbitrary errors. The four batch-0 bindings remain the
immutable historical ceiling. Active receipt verification first checks the sealed manifest, then validates the old
report against that generation's packaged `expected-failures.json`. A candidate's allowlist can only shrink relative to
tooling's committed policy. Removing a candidate exception never invalidates the prior active receipt and never permits
that exception in the candidate report. Fresh E2E reports must name the exact assembled candidate path.

`--evidence` retains `landing-status.json` with the refusal reason and phase even
when preflight refuses before any gates execute. Once qualification starts,
`companions.log`, `selftest.log`, `e2e.log`, incremental `checks.json`, and
`private/` (complete private logs and fresh E2E report) survive gate or report
validation refusal. Gates that did not execute have no fabricated logs. Use a
fresh evidence directory for each supervisor attempt.

Batch 1 unit 1 repairs the legacy-scope, queue-receipt and required-object seams;
only A6-03 writer-frozen-admission remains expected to fail. The legacy replay
checks exact bold scope, visible malformed-scope quarantine and actual overlap.
Normal admission consumes the unchanged agreed packet and real dry-run bytes.

Packet admission receipts use `packet_receipt.py` for both writers and all queue,
plan and handoff readers. Version 2 JSON binds the packet hash, measured and
reviewed bases, complete structured scope report and its canonical SHA-256, or
explicit supervisor-acceptance provenance. A reviewed report must explicitly
attest `complete: true` with an empty `blockers` array; an empty findings list
alone cannot authorize admission. Version 1 and historical unbound receipts
need a fresh dry-run or explicit acceptance; they never authorize admission.
Malformed queue packets remain in place and cannot launch a writer. The chooser
isolates them, retains their bytes under `queue-quarantine`, publishes a precise
`ALERTS-queue-packet-*.json` diagnostic to health, and continues unrelated work.
An exact repaired scope resolves the diagnostic; actual overlaps still hold.

Production services use `sup/run-landed.py`, as recorded in `units/`. It verifies the active receipt and tooling ref,
resolves one generation, masks its pointer directory in a private mount namespace, and pins the pilot and all companion
roots read-only in a mount namespace for the entire process and its children. State, runs, logs, locks and review
custody remain host-owned. A current-pointer switch cannot redirect an already pinned process's helpers. Root lock files
and diagnostic logs have explicit writable runtime mounts, including watchdog, roadmap, tracker and baseline locks and
the p2defer log. Prep's instance-dependent lock follows `BALOOT_LOCK_ROOT`, supplied by the launcher, so every slot
keeps its original exclusion without writing source. Bootstrap preserves existing slot lock inodes. The launcher
regression executes the production lock statements, writes every declared runtime member, and proves the same process
cannot overwrite a qualified source file. Prep must not redirect a landed invocation through the older
`.ap3-current.json` worker snapshot selector. Directly edited source is never a service input.

Normal activation compares live bytes with the previous qualified manifest,
retains old generations, writes qualification/landing receipts and a recovery
journal, compare-and-swaps `refs/heads/tooling`, and atomically replaces `current`.
It then queues a real `ap3-sync` command in `codex-tasks/sknana-cmd`. Unknown or
interrupted activation blocks execution and health reports CRIT. Repeating the
same clean landing reconciles an interrupted ref/pointer/sync transaction; it
never authorizes a new source tree with an old receipt. Tests cover interruption
after the ref CAS, tampered live files, missing companions and in-test mutation.

## First supervisor installation

No live tree or services were changed by this batch. The paused supervisor must
resolve the held live diffs into candidate batches and restore the physical live
source to tooling HEAD. Install/reload the fenced unit definitions while paused;
`--bootstrap` checks the unit files and rejects ExecStart overrides. Preserve the
existing runtime pool/configuration; it is not source qualification evidence.

After the candidate has been reviewed and committed, use the same dry-run first,
adding `--bootstrap`. A real supervisor invocation with `--bootstrap` exchanges
the original directory and the generation symlink in one Linux `renameat2`
RENAME_EXCHANGE operation. The code-only companion directory aliases route through the same current pointer; the worker sync packer therefore reads the qualified companions. It retains the original code directory as
`ap3-landed/bootstrap-previous` and moves its runtime directories into
`ap3-landed/runtime` before lifting the journal fence. It refuses dirty live code;
there is no copy-selected-files or dirty-preview promotion flag. The supervisor
must keep the pilot paused during this first migration. Subsequent landings use
only the atomic current-pointer replacement and need no running pilot.

`land.sh --check-live <tooling-worktree>` verifies the installed manifest and
live/tooling equality without starting the pilot. A landed watchdog calls the
same verifier and emits `landed-generation` CRIT on mismatch.

E2E's adapters inject external effects, synthetic authoritative inputs and the
authorization substitution detailed below. It executes the production chooser/remedy/producer, signed-evidence
parser, finalizer/replay, shell dry-run producer, admission/custody, writer gates,
guarded push and PR-creation loop, review/CI/merge validators and the complete
mutex/intent/PUT/journal transaction. The miniature plan is passed to the real
Completion engine rather than installing a fake replacement for the fixed live
v53 approval. Telegram uses synthetic chained answers; unhold transport is captured,
and the real continuation verifier resumes the central lifecycle. No live owner
answer, GitHub mutation, Telegram send, model, service restart or sync is executed.

## Round 1 bootstrap requirements and qualification limits

Bootstrap requires all eight fenced units, including CI feedback, main baseline,
and owner Telegram. Their launcher entries share the writable state/lock/log
mounts; the hardened owner launcher explicitly grants writes to `ap3-landed/runtime`.
CI feedback's `sup/.ci-feedback-seen` is a runtime member too. The gate
scans every `.service` and `.conf` under `--services-root`, including disabled
registered units and drop-ins. Every unit referencing the pilot or aliased code directories
(including WorkingDirectory) must use only direct fenced Exec commands. Exec
changes in drop-ins refuse and must be folded into reviewed base units. Unknown
references refuse; a launcher path mentioned in a shell argument is insufficient.
The independent proxy-relay tree and physical conductor dispatcher code do not
require a pilot launcher. References to aliased code or mutable conductor members
still refuse, including relative command paths under a tools WorkingDirectory.

The gate inventories `/etc/crontab` and `/etc/cron.*` plus `crontab -l`; all pilot
or aliased-code references in cron refuse and must be migrated to fenced units. If user
crontab access fails, bootstrap refuses. `--user-crontab /path/to/export` accepts
a complete supervisor-exported inventory (empty only when no crontab exists).
`--cron-root` and `--services-root` support private fixture inventories; production
operators must supply the complete actual inventories, not sanitized subsets.
Unit files and exported cron entries are reviewed install-time evidence, not a
claim that systemd's in-memory loaded state was queried. Reload reviewed units
while paused before the supervisor proceeds.

Conductor is never replaced with an alias: its mutable backlog, dispositions,
ACTIONS, playbook, PID, lock and log files remain in its original physical
directory. A generation retains a snapshot for qualified imports, including YAML.
Only devtools, localci and sknana-tools directories can be aliased. Unknown
PID/lock/log/state markers and symlinks refuse; the two reviewed runtime members
below have explicit inode-preserving writable binds. Companion snapshots preserve PowerShell, text and
extensionless inputs, including `kw-egress-inputs`, alongside source; no suffix
allowlist silently drops them. Backup and bytecode exclusions require retained relocation before aliasing.

Before any exchange or ref promotion, bootstrap requires the live directory and
runtime members to share the deployment filesystem, rejects mount points and
runtime symlinks, and checks destination collisions. Cross-filesystem or symlinked
runtime requires an explicit supervisor migration first; no automatic copying
changes lock custody. The check repeats at exchange time.

The launcher resolves its own immutable path and re-execs there before importing
`landing`; a pointer change after that resolution refuses the start for retry.
The existing namespace then pins all helpers for the lifetime of the process.
Qualification removes any previous E2E report immediately before the E2E command,
requires a new report, and binds raw-file and canonical report hashes into its
check row. Active/recovery verification checks the canonical report binding.

E2E uses production APIs and extracted shell transaction functions; it does not
invoke `baloot.sh` or `prep.sh` as whole daemons. It patches
`plan_remedy.load_allowed=True`, `plan_overlays.load_effective`, `plan_owner.Owner`,
`plan_remedy.run_child` and the model launcher. In particular, `load_allowed=True`
skips the production plan authorization check; this seam is fixture-authorized,
not an end-to-end proof of production authorization. These substitutions and the
remaining finding-bound EXPECTED_FAIL seam remains part of the supervisor's review.

`land.sh` runs the candidate's own `landing.py` and tests. Qualification is
self-attestation: the supervisor's independent review of the gate and exception
policy is the trust boundary. A maliciously edited gate could approve itself.

`test-isolated.sh` requires `PILOT_CODEX_INSTALL`, `PILOT_TEST_HOST_HOME` and
`PILOT_TEST_HOST_CONFIG`. Landing derives them from the invoking account's passwd
home, its physical `.config`, and its installed
`.npm-global/lib/node_modules/@openai/codex`, replacing caller-supplied values.
Inside an existing wrapper, landing takes the host home from its read-only
`/run/pilot-test-isolation.json` context. Tests write only their private state.


## Round 2: complete preflight and retained migration

`--dry-run --bootstrap` reports **every independent blocking prerequisite** as
JSON rows with `class`, `path`, `why`, and `remedy`. With `--evidence DIR` it also
writes `bootstrap-prerequisites.json` there. It collects companion, runtime,
service, cron, tracked/untracked live differences, transaction/backup, candidate
cleanliness/history and qualification-source prerequisites before refusing.
It performs no qualification or activation when this inventory is blocked.
Unreadable inventory directories refuse rather than silently omitting members.
Qualification failures can only be determined after prerequisites are resolved.

No migration is implied by bootstrap. First review the separate plan:

```sh
bash sup/land.sh --prepare-bootstrap --tools-root /home/khalid/work/codex-tasks /path/to/candidate
# Only the supervisor, after reviewing that plan and quiescing archive writers:
bash sup/land.sh --prepare-bootstrap --apply --tools-root /home/khalid/work/codex-tasks /path/to/candidate
```

The default operation reads only. `--apply` uses a durable intent manifest and
same-filesystem, no-replace rename to retain original bytes, modes and directory
contents under `codex-tasks/ap3-landed/bootstrap-relocated/<timestamp>/members/`.
`manifest.json` records every original relative path, SHA-256, size and mode,
including directory/empty-directory entries. No delete, overwrite or cross-device
copy fallback exists. Pending intents resume after checking source/archive hashes;
repeated completed application is a no-op. Symlinks, special files, mounts,
foreign devices, changed members, collisions and held locks refuse. Quiesce
archive writers during supervisor application. This operation never edits units,
production refs, runtime locks or pilot source.

| Member class | Decision and reason |
| --- | --- |
| Dot directories/files, `node_modules`, ordinary source/data | Code: copied and qualified, including dot members and dependencies formerly skipped; symlinks/special files refuse. No generic hidden-directory exception. |
| Any ancestor named `*.bak*` or `bak-*` | Backup: retained archive, preserving the whole subtree. These are historical copies, not executable inputs. |
| `__pycache__`, `*.pyc` | Derived cache: retain bytes in archive; source is independently qualified. |
| `devtools/fix-gate-dart-selector-evidence-20261102T095421192160Z` | Reviewed historical investigation: archive the entire directory (logs, receipts, fixture repos, scripts and backups together). A log inside it is evidence, not active runtime. Other evidence/run directories get no blanket exception: ordinary code is qualified and unknown mutable members refuse pending review. |
| `localci/.locks` | Runtime directory: the complete original directory/inodes remain in `bootstrap-companions/localci/.locks`; bind it writable over the empty generation directory for every launcher and its children. Port locks cannot be split. |
| `sknana-tools/.cmdlink.sh.safe-edit.lock` | Runtime file: original inode retained in `bootstrap-companions/sknana-tools/` and bound writable over its generation placeholder. Never archived or individually moved, even while held. |
| Other PID/lock/log/state members | Refuse until a reviewed runtime bind or historical archive classification is added. Never silently omit an unknown mutable input. |

The original companion directories are retained by the existing atomic parent
exchange; runtime members are never individually moved. After aliasing, all
execution that needs writable adjacent locks must use the landed namespace;
unfenced tools see readonly placeholders and fail closed. During the first
exchange, the supervisor must quiesce code/archives while leaving lock custody
intact. Runtime bind tests prove that a held port lock is still excluded through
the launcher and has the identical inode. A non-bootstrap fixture creates private
runtime custody when no retained original member exists.

The owner entry grants the runtime root, which contains both
`baloot-log.txt` and `.prep-claim.lock`; the old `write-paths.conf` must be retained
outside the systemd inventory while paused. Filesystem protection now belongs
to the launcher's single bubblewrap namespace, as detailed below. Retained
companion runtime paths are mounted writable over their pinned placeholders.
The preflight lists the old drop-in separately. No infrastructure proxy/dispatcher
unit needs to be edited or removed just to satisfy bootstrap.

The supervisor must complete these live steps while the pilot remains paused:

1. Review/commit the qualified candidate and resolve the live source prerequisites.
   Confirm every pilot timer and all eight pilot services are stopped before
   installing units; keep them stopped through bootstrap. Quiesce companion code
   and archive writers too: `/proc/locks` detects held locks, but cannot detect an
   unlocked file still open for writing.
2. Run the real user-manager smoke below from a real user session. A successful
   run is a hard gate for the hardened owner unit and for activation/resume; a
   denied bus or failed probe must be resolved before proceeding. The private
   smoke needs no installed-unit changes, so run it before the short live
   installation window.
3. With `PYTHONDONTWRITEBYTECODE=1` exported, run the reviewed
   `--prepare-bootstrap --apply` immediately before bootstrap. Export a complete
   successful `crontab -l` to a readable file (empty only if no crontab exists)
   and pass `--user-crontab /absolute/export`. Avoid intervening Python/tool runs
   that could create new caches or backups; any new archive rows require another
   prepare pass. Retain the relocation manifest/archive permanently.
4. Install the eight reviewed base units, retain `write-paths.conf` outside the
   systemd inventory, run `systemctl --user daemon-reload`, and run
   `land.sh --bootstrap` with the reviewed arguments back to back. Keep existing
   `live.conf` drop-ins that only set `BALOOT2_SHADOW=0`. Do not start timers or
   services between installation and bootstrap: the live `sup/run-landed.py` and
   required `ap3-landed/runtime` do not exist until bootstrap completes. Premature
   starts fail closed; the owner service would restart every ten seconds.
5. Verify the installed generation with `--check-live` before the separately
   authorized activation/resume. On any refusal, keep everything stopped, resolve
   the reported prerequisites and repeat the necessary preflight/prepare steps.

Real user-manager smoke command (hard gate, from a real user session):

```sh
python3 -B sup/tests/systemd_landing_smoke.py --evidence /absolute/private/smoke-evidence
```

It creates a private deployment and disposable Git repository with synthetic
fixture receipts, copies the actual launcher/landing code, and runs all eight
entry paths via `systemd-run --user --wait --pipe --collect`. All security,
resource and environment properties come from the reviewed base units with
private paths substituted; restart is disabled so probes terminate. Only entry
bodies are replaced with inert probes for runtime writes, companion locks and
readonly code. No real daemon, operator credentials or installed unit is used.
It records per-unit argv/properties/logs and refuses if any probe fails. A denied
user bus is an unverified host prerequisite, never a passing systemd test.

Round 4 runtime contract: pilot `baloot-state` and `baloot-runs`, every
`RUNTIME_FILES` member (including the stable lessons lock), and the mixed
`autoreview` tree use writable host custody. A fresh review directory is created
with writable modes; it must never be copied with sealed generation modes.
Bootstrap retains the original review directory and all job/lock inodes. The
launcher pins qualified review files such as `MODE`, `cloud/system.md` and
`cloud/pool` read-only over runtime placeholders. Job directories `done`, `logs`,
`fullcheck`, `attempts`, `failed`, all cloud members except `system.md` and `pool`,
review logs and dynamic review locks remain writable and are excluded from
candidate packaging. This reconciles the sync packer's `host_local()` rules with
the launcher's mounts; qualified policy files remain part of the generation.

Companion code remains read-only. In addition to retained companion locks,
`COMPANION_OUTPUT_DIRS` binds `localci-reports`, `autoreview` (merge-decision shadow
logs) and `packet-records` from the physical host tools parent. These cover
`__file__`-relative sibling writes from pinned modules without binding the whole
tools parent, whose code aliases point back into `current`. Private fixtures
without companion aliases use `runtime/codex-tasks` as their output custody.
The owner launcher's physical tools/runtime grants cover these mounts.
Tracker scratch data belongs in `baloot-state/tracker`, including its dormant
legacy collector. Landed `add-stack.sh` records `baloot-state/stack-proposals`
instead of modifying the qualified overlap registry; the supervisor must review
and land proposed policy changes. Lessons and other qualified-source edits also
require a new candidate and qualification, never a writable source-tree grant.

The smoke uses the same production bootstrap exchange for pilot and companion
aliases, retained review jobs and companion lock custody. Property path
translation uses one substitution pass so an evidence directory beneath the
production tools prefix cannot be rewritten twice. Every required working/write
path exists before systemd starts. Probes create and rename nested review jobs,
append every runtime file, write all companion output directories, and reject
source/config writes and removal. Per-unit journal output is retained too,
including the owner's journal-only probe output. The local regression reproduces
the owner's filesystem and write grants with bubblewrap; the real user-manager
smoke remains mandatory for systemd exec setup and the installed AppArmor policy.

Transient jobs are a separate process boundary: a user manager does not inherit the submitting pilot's mount namespace.
Cleanup, tracker, watchdog delivery, owner/GitHub questions, lock reminders and every supervisor-wake scheduler must
therefore execute `/usr/bin/python3 -B .../sup/run-landed.py <helper>` directly. The seven `HELPER_ENTRIES` extend the
entry allowlist without adding installed base units. Watchdog transient jobs retain their manager `TimeoutStartSec`
budgets and selftest arguments. Retained owner-outbox records with the exact old raw-bash notifier suffix are upgraded
when dispatched, so queued work also re-enters the launcher. The integration tests run all eight base entries and seven
helper entries against the same runtime mounts, capture actual scheduler argv, and verify legacy outbox upgrades. No raw
pilot script is handed to the manager at the production scheduling sites.


## Additional operating contracts

See [sandbox, sync and recovery contracts](LANDING-operations.md) for the
owner launcher, worker transport, retained resume/recovery notes and generation
identity format. These procedures do not authorize deployment or live operation.
