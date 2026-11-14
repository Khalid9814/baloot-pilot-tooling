# Connected scenario internals

`../run.sh` remains the one isolated entry and `../run.py` keeps one `Scenario`
instance, its fixture lifecycle/helpers, report finalization and the exact
26-seam sequence in `main`. Seven method domains organize foundation, planning,
agreement, admission, execution, review and completion. They share the same
scenario instance and public call-time dependencies. No stage is independently
launched and no assertion, handoff, timeout or expected-failure rule changes.

The certificate verifies all 37 original methods and the exact main body bytes.
Only GitHub-hosted qualification executes the connected scenario; local checks
parse sources and verify extraction metadata without importing the runner.
