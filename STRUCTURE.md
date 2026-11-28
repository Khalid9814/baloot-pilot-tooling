# Source structure

The public entry paths remain stable. The owner-approved delivery sequence,
review gates and qualification evidence are in [ROADMAP.md](ROADMAP.md).
Delivery numbers do not redefine the original repair12 S-stage numbering.

| Public entry | Internal domains |
| --- | --- |
| `prep.sh` | `sup/prep/` (S1, #31) |
| `baloot.sh` | `sup/baloot/` |
| `sup/owner_telegram.py` | `sup/owner_telegram_parts/` |
| `sup/landing.py` | `sup/landing_parts/` |
| `sup/plan-next.py` | `sup/plan_next_parts/` |
| `sup/plan_evidence.py` | `sup/plan_evidence_parts/` |
| `sup/agreement_producer.py` | `sup/agreement_producer_parts/` |
| `sup/isolate.py` | `sup/isolate_parts/` |
| `watchdog.py` | `sup/watchdog_parts/` |
| `sup/health_invariants.py` | `sup/health_parts/` |
| `sup/cmdlink-worker.sh` | `sup/cmdlink/` |
| Cloud review entry | `sup/cloud_review/` (S8, #30) |

Public Python wrappers preserve signatures and pass public-module dependencies
at call time, including supported monkeypatch and borrowed-method contracts.
Static extraction certificates retain original source identities, moved-method
inventories and any explicitly scoped adaptations. They do not replace runtime
qualification. Shell bootstraps verify the immutable source closure before use.
The cmdlink distribution remains one standalone script assembled from bounded
source modules; its historical 644-line output is an explicit exact-byte exception.

Unittest discovery remains at `sup/tests/test_*.py`. Extracted test bodies live
in non-TestCase mixins under `sup/tests/support/`, retaining public test classes,
fixture helpers, assertions and discovery IDs. E2E has one connected scenario
and entrypoint at `sup/tests/e2e/run.sh`; internal methods live in
`sup/tests/e2e/parts/`. The original 26-seam main sequence is retained.

## Size policy

[S12 policy details](sup/checks/S12.md) define the existing 600 physical-line cap
for all first-party text, including other suffixes and extensionless files, and
a new implementation limit of 256 KiB per first-party file. No undocumented
repair12 byte ceiling is claimed. Binary evidence obeys the byte limit.

`sup/checks/size-debt.json` is empty: all 18 original Python/shell exceptions
have been retired. `sup/checks/other-text-debt.json` version 2 retains 11 exact
path/blob/SHA-256/line/byte exceptions for historical evidence, archives and
extraction certificates. Their bytes cannot change, their limits cannot grow,
and retired entries cannot return. The operating guide was split into
[LANDING.md](sup/LANDING.md) and [LANDING-operations.md](sup/LANDING-operations.md)
without deleting retained contracts. Sealed vendor sources and the generated
cmdlink output are separately verified exemptions, not general size waivers.

Use `python3 -B sup/checks/size_guard.py --root <candidate> --git-root <source>
--base <trusted-parent> --tools-root <assembled-tools> --report <evidence.json>`.
The supervisor/CI supplies the task-specific `TRUSTED_PR_BASE`; candidate HEAD
and historical fallback are never authority. `PILOT_SIZE_GIT_ROOT` supplies Git
history for a Git-free assembly while bytes come from `PILOT_TREE`. Landing
passes its custody-checked source root and trusted base into qualification.
Selftest propagates these values and checks the assembled companion output too.

The guard scans physical candidate members plus tracked names. On a development
checkout this conservatively includes ignored physical files; on a frozen
candidate it checks the shipped inventory. Only `.git` and the existing runtime
custody classifier are excluded. Genuinely omitted tracked files have no shipped
bytes. Read-time disappearance, unreadable paths, symlinks, nonregular members,
malformed text and incomplete scans fail closed. Historical S1 migration flags
cannot authorize unrelated S12 exceptions; the first S12 exception set must
match both its recorded delivery-12 anchor and the task-specific trusted base.

## Verification and custody

Static source checks include `sup/checks/verify_prep_extraction.py`,
`owner_telegram_extraction.py`, `provider_extraction.py`,
`function_extraction.py` and `landing_extraction.py`. Their hosted regression
cases validate method inventories, retained class fields and original-byte maps.
Local work is development/review/static-only. Provisioning, isolation, selftest
and connected E2E qualification run in hosted CI (GitHub-hosted runners) for each exact candidate.

Snapshot retirement in `sup/prep/snapshot.py` retains referenced, leased, young
or undecidable candidates. Directory cleanup tolerates individual unreadable
procfs fields and relies primarily on the inherited shared directory flock;
invisible holders must retain a lease. Old regular-file snapshots require a
complete, stable liveness scan because they may have no lease. `sup/snapguard.py`
uses the same helper and an inherited file lease. See [prep custody](sup/prep/README.md)
and [baloot extraction](sup/baloot/README.md).

`companion/` remains byte-identical vendor source sealed by its manifest. Both
the trusted manifest and each member's bytes/executable bit are checked before
size exemption. A provenance migration requires independent owner approval.
No deployment or live pilot operation is authorized by these source changes.
