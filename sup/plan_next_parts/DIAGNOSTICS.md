# Agreement diagnostics and selected admission evidence (A1-16/17)

Action identities retain meaningful error, completion and lock causes while
normalizing disposable agreement replay paths. Missing artifacts have a typed
reason and canonical relative source; malformed or redirected evidence remains
invalid. The full original diagnostic stays in the action record.
Legacy actionable skips use the same publication, severity and identity rules.
Their slice and normalized cause remain distinct; completion-observation errors
are critical even when the completion engine has no separate problem entry.
Actionable skips are retained independently of the ordinary reason display cap.

Hard causes lead the human reason; within the same severity, ready-item blockers
precede missing-packet requests. Each summary line is bounded after path
normalization, while all original details remain in the action record. Expected
preparation/lock waits are WARN; invalid agreements, observation failures,
ambiguous completions and hard execution errors remain CRIT. Watchdog consumes
that severity; malformed telemetry is an unknown observation, not a success.

Wait clocks track each slice/stage, including WRITE and agreed-but-blocked work.
Normal resolution/unlink races do not become telemetry incidents. Producer
failure records are serialized per slice: another slice's success cannot erase
them. The notification identity binds the remaining failure causes without
embedding temporary paths or full trace inventories. Unbound historical errors
remain visible until reconciled.

Producer stdout contains bounded summaries and retained artifact locations.
Errors preserve full diagnostics in state before bounded stderr publication;
health-record corruption cannot erase that new diagnostic. Complete per-round
inventories remain in their original artifacts.

Admission no longer inventories unrelated retained agreement histories. Both
ordinary and strict Provider backends still run the full verifier. A selected
completed generation is hashed before and after verification, then checked at
revalidation/publication; changed, missing, added or redirected selected evidence
refuses admission. Root status.json is advisory bookkeeping only. Relevant
authority/queue/plan/packet/main/PR snapshots retain their prior checks.

Hosted tests cover real sealed replay failures, distinct hard causes, the actual
watchdog consumer, mixed slice results, large output, both CLI entrances, strict
publication, unrelated history progress, verifier refusal and selected tampering.
Local validation is static only. Exact-head GitHub Codex review and complete
hosted qualification remain required before merge; this is not live acceptance.
