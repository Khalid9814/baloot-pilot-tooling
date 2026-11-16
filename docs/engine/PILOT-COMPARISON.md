# Pilot comparison and engine decision (2026-11-16)

Status: supervisor decision under owner delegation, pending the joint
Aqar/Baloot comparison report. The owner may override it.

## Owner decisions this is based on

1. The supervisor of `baloot-pilot-tooling` is the Suknana supervisor session.
2. The supervisor may take the Aqar pilot or the Baloot pilot into the
   projects, whichever is better than what exists.
3. `baloot-pilot-tooling` is the approved shared-engine base until the
   comparison report says otherwise.

## Evidence (read-only, 2026-11-16)

Both pilots descend from one code base: the same entry points (`prep.sh`,
`gate.sh`, `mergegate.sh`, `premerge.sh`, `governor.py`, `watchdog.py`,
`tracker.py`). They have since diverged.

| Item | Aqar (`KhalidWorks/aqar-autopilot`) | Baloot (`baloot-pilot-tooling`) |
| --- | --- | --- |
| Runtime state | Running on khalidWorks; last merge 2026-11-16 | Stopped on purpose by the owner (repair12, 2026-11-12); not a crash |
| Tracked files | 524 | 1609 |
| Files naming the project | 357 | 927 |
| Hard-coded `/home/khalid` lines | 647 | 1470 |
| `watchdog.py` lines | 139 | 597 (split into `sup/watchdog_parts/`) |
| `gate.sh` lines | 295 | 554 |
| `mergegate.sh` lines | 188 | 321 |
| Agent rules | `AGENTS.md`, one file, explicit order of reading | Spread over `SUPERVISOR.md`, `LESSONS.md`, `ROADMAP.md`, `STRUCTURE.md` |
| Test entry | One command, `bash tests/ci.sh`, bubblewrap sandbox, golden scenarios | Hosted `pilot-qualification` workflow, selftest + one connected E2E |
| Release to machine | Manual `sup/safe-replace.sh`; deploy tool not built yet | Generations and rollback via `sup/land.sh` (`sup/LANDING.md`) |
| Suknana support | None; khalidWorks only | Built in: `companion/sknana-tools`, units already installed |

Shared modules differ heavily after normalising the project name
(diff lines: `governor.py` 281, `watchdog.py` 710, `gate.sh` 755,
`mergegate.sh` 381, `premerge.sh` 177, `tracker.py` 12, `route-model.sh` 7).
Neither is a drop-in replacement for the other.

### Suknana (Windows 11, read-only check via Desktop Commander)

- WSL distribution `UbuntuSSD`: systemd as PID 1, about 9 GB assigned and
  about 8 GB available inside, 8 CPUs, 813 GB free disk.
- Present there: `bwrap`, `gh`, `codex`, `node`, `python3`, `jq`, `flock`,
  `git`, `psql`. Missing: `claude` CLI.
- Already installed: `~/work/baloot-autopilot3` (not a git checkout), user
  units `baloot-autopilot-prep1..4`, `baloot-governor`; running
  `baloot-cmdlink`, `baloot-link`, `baloot-netwatch`, `baloot-relay-tunnel`.
- Windows itself had about 1.1 GB free because the WSL VM holds its memory.
- Distribution `Ubuntu` failed to start (`Wsl/Service/E_UNEXPECTED`); untouched.

## Decision

Keep the Baloot pilot in this repository as the engine. Do not replace it
with the Aqar pilot. Reasons:

1. It is the owner-approved engine base.
2. Its safety machinery is larger and already split (watchdog, gate,
   landing generations with rollback).
3. Suknana already runs its companion side; Aqar has no Suknana path.
4. Its stop was an owner decision, not instability.

Take from Aqar what Aqar does better, one change per PR:

| Order | Import from Aqar | Why |
| --- | --- | --- |
| 1 | `AGENTS.md`: one agent-facing rules file | Every agent reads the same rules first (this PR) |
| 2 | One local test command that mirrors CI | Agents can run the gate locally before pushing |
| 3 | Golden scenario tests for behaviour-preserving changes | Catches silent behaviour drift during engine work |
| 4 | Decision records next to mechanisms (`docs/decisions/`) | Keeps the reason for each guard with the guard |

## Engine direction (shared engine, one profile per project)

The project name and machine paths are hard-coded in hundreds of files in
both pilots. The first engine step is a project profile: repository,
directories, secret locations by name, unit names and gate command move into
one profile file per project, with tests proving the Baloot behaviour is
unchanged. Aqar moves onto the engine later, behind parity tests, while both
pilots keep running.

## Not done, waiting for the owner

- Lifting the repair12 stop of the Baloot pilot, or running anything on
  Suknana.
- Whether the active Codex repair12 branches (`codex/repair-issue12-*`,
  `-21-*`, `-22-*`) come under this supervisor.
- Installing the `claude` CLI on Suknana.
- Any merge. Merges keep requiring the owner's consent.
