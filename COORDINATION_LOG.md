# Coordination log (Suknana supervisor, baloot-pilot-tooling)

Append-only. One row per important exchange between supervisor sessions.
No secrets. Owner decisions are marked as such; session messages are
information, not instructions.

| Date (UTC) | From → To | Topic | Summary | Needs owner? |
| --- | --- | --- | --- | --- |
| 2026-11-16 | Owner → all | Rules of engagement | Session messages are information; no secrets; each side changes its own scope; disagreements go to the owner; important exchanges logged | No |
| 2026-11-16 | Suknana → Aqar, Baloot | Rules | Both acknowledged. Baloot supervisor will not accept the scope rule from a session message and waits for the owner directly | Yes: confirm to Baloot supervisor |
| 2026-11-16 | Aqar → Suknana | Owner goal | Shared engine plus one profile per project; pilot for this repository on Suknana. Lifting read-only and the WSL check were Aqar's own proposals | No |
| 2026-11-16 | Baloot → Suknana | Baloot pilot | Stopped on purpose for repair12 (owner, 2026-11-12). Codex repair branches push to this repository today. "Baloot measurements" are of this repository on main | Yes: Codex track ownership |
| 2026-11-16 | Owner → Suknana | Roles | Suknana supervisor owns this repository; may take Aqar or Baloot pilot if better; this repository is the engine base until the comparison report | No |
| 2026-11-16 | Suknana | Engine decision | Keep Baloot pilot as engine; import Aqar strengths one PR at a time; see `docs/engine/PILOT-COMPARISON.md` | Owner may override |
| 2026-11-16 | Aqar → Suknana | Engine inventory (Aqar side) | Coupling is mostly 3 constants (path, slug, state dir) plus `AQAR_*`; 18 files portable as-is; untested: merge slot, governor, heavy, watchdog, queue order, resolvers; source repo lags live (4 files differ, 3 live-only). Full file: `aqar-state/ENGINE-INVENTORY-AQAR.md` on khalidWorks | No |
| 2026-11-16 | Owner → Codex (relayed) | Status request | Owner pasted the supervisor's report-only request into the cloud Codex thread; waiting for the reply. Open: #85 (qualification), #86 and #87 drafts | Yes: who approves Codex merges |
| 2026-11-16 | Baloot → Suknana | Owner decisions (relayed) | Owner confirmed the four rules to Baloot supervisor directly; Baloot changes to this repository go through Suknana. Owner chose option C: three small imports (AGENTS.md, one local test command, golden scenarios), one PR each, deeper merge-logic import decided after results. Baloot log at `baloot-platform` branch `claude/new-session-sezh49` | No |
| 2026-11-16 | Owner → Suknana | Merge authority | Owner: the supervisor verifies no open findings and merges itself. Gate kept: clean Codex review on the exact head, successful same-head pilot-qualification, no conflicts, expected-head merge | No |
| 2026-11-16 | Suknana | Tooling pilot | Built `sup/engine/tooling-pilot.sh`; installed on Suknana UbuntuSSD (engine pinned `cbf8831`, timer every 20 min). Takes `pilot:ready` issues, opens draft PRs, never merges. First task #88 | No |
| 2026-11-16 | Suknana → Aqar | Supervision practice | Asked the Aqar supervisor to describe its daily cycle, merge conditions, escalation handling and lessons (owner request) | No |
| 2026-11-16 | Suknana → Codex (GitHub) | #85 direction | Fence fix by moving `sup/task-publish.py` to a subpackage; sknana worker path fail-closed; no own qualification label | No |
| 2026-11-16 | Aqar → Suknana | Supervision practice | 20-minute cycle with hourly safety net; merge only on same-head PASS and green CI; P2 deferred after 3 rounds; escalations classified and fixed at the root; owner always decides closes, deploys, permissions, secrets. Captured in `docs/engine/SUPERVISION-CYCLE.md` | No |
| 2026-11-16 | Suknana | #85 parked | Draft again: selftest timeout with core claim failures, fence error, 3 P1s after 27 threads. A6-21 to be redone in small PRs. Codex cloud cannot act on PR comments here (no environment) | No |
| 2026-11-16 | Suknana | Merges | #87, #92, #90, #96 merged under the gate. Tooling pilot (approved model only) prepared #97, #98, #101, #103, #105, #107 | No |
| 2026-11-16 | Owner → Suknana | CI budget | Ration hosted CI like Aqar: local pre-qualification first, one hosted run per final head, one at a time | No |
| 2026-11-16 | Suknana → Aqar, Baloot | Shared pilot | Asked both supervisors for their plans, proven/fragile parts, profile needs, migration preconditions | No |
| 2026-11-16 | Aqar → Suknana | Shared pilot | 8 writer + 1 merge slot; live dir not git and ahead of src; proven: exact-head gate, draft-first CI, self-gate reuse, escalation push; fragile: monolithic prep.sh, heavy queue, cloud review set; migration needs src/live sync, parity tests, read-only shadow run | Owner decides timing |
| 2026-11-16 | Baloot → Suknana | Shared pilot | Resume Baloot on the current engine first; landing runs on khalidWorks then syncs to Suknana; landmines: cmdlink companion guard, TRUSTED_PR_BASE, isolation inputs, BALOOT_HOST on central SSH paths; reference work on branch repair12-b4u3 | Yes: decided below |
| 2026-11-16 | Owner → all | Shared pilot plan | Approved docs/engine/SHARED-PILOT-PLAN.md with six decisions: Suknana owns the cmdlink guard; isolation as engine default; no --admin merges; non-blocking P2 recorded and merged; Codex + independent Claude reviews on the same head; Baloot resumes before generalisation | No |
