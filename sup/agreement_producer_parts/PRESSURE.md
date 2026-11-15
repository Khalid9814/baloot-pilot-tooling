# Remedy pressure observations and bounded recovery (A1-13)

Prep and advisory agreement scheduling use the same remedy service. Its first
load gate records the current governor observation and the first deferred time.
A second gate, still under the remedy reservation, re-reads governor capacity
before spending a worker attempt. A missing admission row never grants capacity.
Green permits work; yellow permits DRY_RUN immediately and other remedies after
the existing starvation delay. Genuine red remains blocked.

An aged missing/stale/future observation permits only a bounded governor refresh,
not heavy work. The refresh invokes the existing governor with the exact approved
root/state and reuses its metrics and thresholds. A shared 60-second cooldown
bounds refresh failures. Only a successful fresh green/yellow decision permits
work under the normal cost policy. The landed runtime bind alias is accepted
only after samefile verifies it is the contained state directory.

Pressure health uses the current observation even without another scheduling
tick. The oldest pending pressure wait and a stable reason class remain visible;
exact ages and raw observation reasons stay in the state record. Malformed rows,
nonfinite timestamps and future defer times refuse effects and produce an unknown
observation warning without rewriting the invalid evidence.
Valid sustained-red load alerts remain independent: remedy starvation or corrupt
pressure telemetry cannot suppress the existing WARN/CRIT host-load detector.

Hosted regressions exercise both prep and advisory entrances, observation changes
between gates, DRY_RUN cost, stale/future/missing recovery, cooldowns, bind aliases,
health without a tick, and malformed state. Existing isolated planner fixtures
explicitly mock both capacity gates; all original assertions remain. Their entry
and E2E method revisions bind the historical hashes through small sidecars. The
large historical extraction certificates are unchanged.

This is source behavior and CI qualification. It does not authorize live pilot
execution or establish deployment/sync/audit13 acceptance.
