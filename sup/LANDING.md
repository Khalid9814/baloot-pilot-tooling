# Verified pilot generations

Edits belong in a candidate worktree. The supervisor commits the intended range;
`land.sh` refuses dirty, ignored, staged or untracked candidate files and refuses
non-fast-forward promotion. Implementers never run a real landing.

```sh
env -u GIT_DIR -u GIT_WORK_TREE \
  PILOT_TREE=/path/to/candidate PILOT_TEST_TOOLS_ROOT=/path/to/companions \
  PILOT_TEST_LOG_DIR=/path/to/evidence bash /path/to/candidate/sup/selftest.sh

env -u GIT_DIR -u GIT_WORK_TREE \
  PILOT_TEST_TOOLS_ROOT=/path/to/companions PILOT_TEST_LOG_DIR=/path/to/evidence \
  bash /path/to/candidate/sup/tests/e2e/run.sh /path/to/candidate

bash sup/land.sh --dry-run --tools-root /path/to/companions /path/to/clean-candidate
```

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

`land.sh` assembles all tracked pilot files and companion source/data directories,
writes source identity metadata for Git-free frozen evidence producers (including installed read-only modes), checks Python import closure, imports the staged gate and binds the changed speed
APIs, then runs both gates against that assembly. Both before/after manifests must
match. Source and companion changes during qualification refuse promotion. Every
landing entrypoint suppresses Python bytecode writes, including sibling imports;
qualification itself must leave the candidate clean. Every
E2E seam is mandatory; the expected-defect ceiling is bound to tooling's reviewed
allowlist. Batch 0 bootstraps exactly A6-01, A6-02, A5-01 and A6-03. Later batches
must repair these seams and remove their entries; new exceptions refuse landing.
Expected failures are precise consumer replays, never catches of arbitrary errors.
The malformed legacy packet is explicitly removed after its negative replay;
normal plan admission consumes the unchanged agreed packet and real dry-run bytes.

Production services use `sup/run-landed.py`, as recorded in `units/`. It verifies
the active receipt and tooling ref, resolves one generation, masks its pointer directory in a private mount namespace, and pins the pilot
and all companion roots read-only in a mount namespace for the entire process
and its children. State, runs, logs, locks and review custody remain host-owned.
A current-pointer switch cannot redirect an already pinned process's helpers.
Root lock files and diagnostic logs have explicit writable runtime mounts,
including watchdog, roadmap, tracker and baseline locks and the p2defer log.
Prep's instance-dependent lock follows `BALOOT_LOCK_ROOT`, supplied by the
launcher, so every slot keeps its original exclusion without writing source.
Bootstrap preserves existing slot lock inodes. The launcher regression executes
the production lock statements, writes every declared runtime member, and proves
the same process cannot overwrite a qualified source file.
Prep must not redirect a landed invocation through the older `.ap3-current.json`
worker snapshot selector. Directly edited source is never a service input.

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
mounts; the hardened owner unit explicitly grants writes to `ap3-landed/runtime`.
CI feedback's `sup/.ci-feedback-seen` is a runtime member too. The gate
scans every `.service` and `.conf` under `--services-root`, including disabled
registered units and drop-ins. Every unit referencing the pilot or tools tree
(including WorkingDirectory) must use only direct fenced Exec commands. Exec
changes in drop-ins refuse and must be folded into reviewed base units. Unknown
references refuse; a launcher path mentioned in a shell argument is insufficient.
The legacy dispatcher and proxy relay currently refuse this inventory check.
The supervisor must migrate their code/runtime arrangement and reviewed units
before bootstrap; stopping them alone does not satisfy the gate.

The gate inventories `/etc/crontab` and `/etc/cron.*` plus `crontab -l`; all pilot
or tools references in cron refuse and must be migrated to fenced units. If user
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
Registered conductor/dispatcher execution still refuses bootstrap. Only devtools,
localci and sknana-tools directories can be aliased; PID/lock/log/state markers or
symlinks inside them refuse bootstrap and require explicit separation by the
supervisor first. The present host has such markers, so installing these units
alone is insufficient. Companion snapshots preserve PowerShell, text and
extensionless inputs, including `kw-egress-inputs`, alongside source; no suffix
allowlist silently drops them. Backup and bytecode exclusions remain deliberate.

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
four finding-bound EXPECTED_FAIL seams remain part of the supervisor's review.

`land.sh` runs the candidate's own `landing.py` and tests. Qualification is
self-attestation: the supervisor's independent review of the gate and exception
policy is the trust boundary. A maliciously edited gate could approve itself.

`test-isolated.sh` defaults to this host's installed Codex metadata under
`/home/khalid/.npm-global` (override with `PILOT_CODEX_INSTALL`) and masks
`/home/khalid/.config`. These are host-specific read/mount assumptions; tests write
only their private state. Porting requires reviewing those paths and available
bubblewrap/seccomp capabilities.
