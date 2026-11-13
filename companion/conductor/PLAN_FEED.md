# Automatic plan feed

Owner order, 2026-10-31: «المفترض تتوزع تلقائيا على الوكلاء كل مانقص نقعد يبدا الوكيل تلقائي».

The dispatcher calls `plan_feed.feed_cycle()` every 60 seconds, before its
unchanged legacy local queue consumer. No supervisor queueing is needed.
The feed is **ON by default**. `conductor/plan_feed.off` disables new plan
reservations immediately, including a switch appearing during observation.
Removing it enables the next cycle. Existing queued/running jobs are left to
the existing feeder/link; `conductor/PAUSE` remains the global pause.

```bash
python3 /home/khalid/work/codex-tasks/conductor/plan_feed.py --dry-run
python3 /home/khalid/work/codex-tasks/conductor/plan_feed.py --dry-run --json
```

Dry-run prints the next ten eligible slices and every other slice's wait
reason. This is an eligibility forecast; the separately printed free-seat and
load gates still apply to live handoff. It never creates tasks, reservations,
queues or lock files. A GitHub/read/overlap error exits 2 and selects nothing.

`plan_slices.json` contains 768 counted ledger slices and the two explicit
uncounted B owner-held entries (770 unique IDs). The waves enrich existing
IDs, including all 27 WD2 packets, rather than becoming duplicate tasks.
Thirty-two complete published packets are initially linked. B170-X explicitly
allocates no separate PR and is omitted. Rebuild fail-closed from the four
ledgers and three waves with:

```bash
python3 /home/khalid/work/codex-tasks/conductor/plan_catalog.py
```

The import validates each source's 119/35/418/196 count before replacing the
catalog. It can also consume a saved REST comment array with
`--comments-json /absolute/path/comments.json`. It never touches `backlog.json`.
Unknown parent contracts and prose prerequisites remain explicit waits;
question IDs remain owner holds. A sizing row is not marked READY-NOW merely
because it has no predecessor. Runtime admission only promotes a complete
packet after its exact dependencies are merged on main.

Live scheduling:

- Priority: #780, rules v1.4, design, rest; WD2-V0/H0/S0/A0 dispatch first.
- Maximum one new reservation per machine per cycle, within 6/4 seats minus
  running and queued names. Plain remote heartbeat names match supervise.py;
  unknown or older-than-300-second heartbeat means zero remote seats.
- Local `.loadhold` (also `loadgov/.loadhold`) prevents local admission. Remote
  heartbeat load-hold flags/high load prevent remote admission; the remote
  launcher's own hold remains authoritative when it consumes `sknana.queue`.
- Flutter/mobile work stays on sknana. API-only work may use either free host;
  both hosts support disposable loopback PostgreSQL 18.6.
- Read all PR pages/comments/files via REST. A dependency needs both MERGED
  state and a merge SHA ancestral to the observed main SHA. Recheck main/open
  heads before handoff. Frozen umbrella #780 is excluded as BRIEF requires.
- Compare paths with open PRs, active/pending tasks and same-cycle selections;
  also run devtools/overlapcheck.py. Exit 3 waits, exit 2 cancels the cycle.
- No packet: queue one source-read-only terra/sol packet-writing task, posting
  its exact packet on #1527. A later cycle discovers that complete packet and
  queues the implementation after its packet writer exits. Holds/dependencies
  are never waived by a new packet.

`plan_dispatched.json` is the durable outbox, with separate packet and
implementation records for each slice. Save an intent before creating the
task/queue entry; save queued after handoff. Interrupted intents may resume
the same task only if their content hash matches and no running/queued task or
execution artifact proves handoff. A queued phase is never requeued. Writes
are atomic, and existing changed files keep `.bak-YYYYMMDD` copies.

Network observation holds no legacy queue/launch lock. Final handoff shares
the conductor cycle, queue and launch locks in their existing order; it
rechecks plan/state generations, running scopes, capacity, main/open heads and
kill switches. The old conductor FAIL CLOSED guard remains in force.
The loader never writes backlog.json, state.json, pr-states.json, ACTIONS.md,
the P0 header, the playbook, or the generated ROADMAP-LIVE issue body.

```bash
python3 -m unittest discover -s /home/khalid/work/codex-tasks/conductor/tests -v
```
