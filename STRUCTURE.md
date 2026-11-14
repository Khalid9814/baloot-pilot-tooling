# Source structure

`prep.sh` is the preparation entry. It preserves slot arguments, environment,
service paths and exit contracts. Its one retained owner-grant function serves the existing Telegram source
consumer; its explicit ordered stages live in
[`sup/prep/`](sup/prep/README.md); start there for preparation changes.

`baloot.sh` now delegates to `sup/baloot/` with a verified immutable closure;
see that domain's README for the delivery-2 extraction and lifecycle changes.
The other existing entries retain their paths. S8 has also landed: the cloud
review entry delegates to `sup/cloud_review/` (PR #30). The remaining structural
migrations are S2–S7 and S9–S12 in the repair12 agreement; delivery 2 implements
the S2 follow-up but remains subject to its qualification gate. Neither S1 nor S8
claims universal size compliance. See [the execution roadmap](ROADMAP.md) for
the owner-approved delivery sequence and evidence requirements. Existing Python
libraries remain under `sup/` until their assigned split. Delivery 3 retains
`sup/owner_telegram.py` as the public entry while composing method domains in
`sup/owner_telegram_parts/`. Its `Telegram` fixture retains discovery IDs while
test bodies reside in non-TestCase mixins under `sup/tests/support/owner_telegram/`.
Tests remain flat at `sup/tests/test_*.py`; shared fixtures live in
`sup/tests/support/` and have no independently discovered cases. E2E remains one
connected scenario at `sup/tests/e2e/run.sh`.

Maintained verification:

- `python3 -B sup/checks/verify_prep_extraction.py`: byte map, parent Git blob
  reconstruction, recursive shell syntax, 86 function declarations, wiring diff.
- `python3 -B sup/checks/size_guard.py --base <trusted-PR-parent>`: tracked
  first-party Python/Shell cap, with frozen migration debt. The initial base is
  `0c06debbdf31e8d3bd2101eaeb433303917978d8` (accepted only with explicit
  `--migration --base`); the exact pre-policy main commit
  `45b782d09210287ecf4bf3f89557f3ad2ece682e` is the other permitted S1 bootstrap
  base. No other base accepts migration. Selftest requires `TRUSTED_PR_BASE`
  from the supervisor in every context, including nested isolated runs, and
  enforces the guard as part of its script check. Never use a candidate-selected
  head as the trust anchor. For a frozen artifact without `.git`, also supply
  `PILOT_SIZE_GIT_ROOT` pointing at its source checkout; the guard reads candidate
  bytes from `PILOT_TREE` and Git history/tracked names from that checkout.
  Tracked paths missing from the candidate (ENOENT during path lookup only) are
  unshipped and have no bytes that could exceed the cap. Every present tracked
  file is still checked; permission/read errors, malformed source, symlinks and
  non-regular paths fail closed. A missing read after successful lookup is also
  an error; a dangling symlink is never treated as an unshipped path.
  b4-u3 round 8 owns automatic landing/CI-prepare propagation; until it lands,
  the operator must export these inputs. Fixtures that replace environments
  supply their own parent through the same channel (see
  `sup/tests/support/size_policy.py`). Unset parents fail closed. The explicit
  `PILOT_SIZE_BOOTSTRAP_MIGRATION=1` switch only forwards `--migration`; it cannot
  relax an ordinary parent's ratchet. Use it only for S1, then unset it. The
  exact operator command and handoff are in [sup/LANDING.md](sup/LANDING.md).
- `sup/checks/size-debt.json`: exact path/base-blob/count, frozen against that
  initial base. A trusted parent may only retire entries. Existing debt cannot
  grow beyond either its original or immediately preceding base size.
- `sup/checks/other-text-debt.json`: initial report of other first-party text
  over 600 lines, scheduled for S12. Use `--report <path>` for a current report.
  Extensionless/shebang scripts and script suffixes other than `.py`/`.sh`
  remain report-only under the agreed S1 cap; their enforcement is an explicit
  S12 follow-up. This round does not claim universal script-cap enforcement.
  Specifically `.js`, `.PY` and extensionless text remain report-only; the guard
  counts physical lines, so even a very large one-line `.py` passes the line cap.
  Byte-size ceilings are also deferred to S12. Names come from the Git index:
  untracked oversized candidate files are unchecked. S12 must inventory shipped
  candidate paths as well as indexed paths before universal enforcement is claimed.

Snapshot retirement in `sup/prep/snapshot.py` skips individual unreadable procfs
fields and relies primarily on the inherited shared directory flock. It retains
each referenced, leased, young or undecidable candidate and continues sweeping
other eligible directories. The holder contract and visibility limit are in
`sup/prep/README.md`; an invisible holder must retain a lease. The original
landed-path/generation fences precede preview, before the snapshot bootstrap.

Legacy `/tmp/baloot-snap-*` regular files now share retirement in
`sup/prep/snapshot.py` with directory snapshots. Unlike directory leases, old
regular files may have no lease, so any incomplete procfs liveness inventory
retains them. Referenced, leased, young, foreign, linked or undecidable candidates
remain. `sup/snapguard.py` uses this helper and adds an inherited file lease.
The baloot entry now creates a verified directory closure instead of a flat copy.

`companion/` is an explicit vendor exception: byte-identical imported code sealed
by `companion/manifest.json`, whose provenance is verified by `sup/landing.py`.
This unit does not change companion bytes or their manifest. Splitting that
source requires a separate owner-approved provenance migration.

New modules and checker files may be hidden by this worktree's shared Git info
exclude. The supervisor must force-add the complete delivered new-file manifest
before qualifying a committed candidate. No commit is made by this unit.

Delivery 4 keeps `sup/landing.py` as the supervisor transaction entry and moves
48 functions into seven explicit `sup/landing_parts/` domains. Landing tests
retain their public class and IDs through `sup/tests/support/landing/` mixins.

Delivery 5 keeps `sup/plan-next.py` as the fenced chooser CLI and extracts six
`sup/plan_next_parts/` domains, including the unchanged deterministic selection
function. The legacy receipt covers the full extracted executable closure.

Delivery 6 keeps `plan_evidence.Provider` public and splits transport, sources,
history, authority and agreement methods into `sup/plan_evidence_parts/`.

Delivery 7 retains the agreement production state machine in its public class
and splits helpers into `sup/agreement_producer_parts/`. Producer test mixins
retain every assertion and public discovery ID.

Delivery 8 retains isolation fences/coordinator in `sup/isolate.py` and moves
helper bodies to `sup/isolate_parts/`. Public isolation test classes compose
non-TestCase method domains with unchanged assertions and boundary checks.

Delivery 9 separates `sup/watchdog_parts/` observations/publication from the
original ordered detector entry and divides health invariants into
`sup/health_parts/`, retaining public state, classes and CLI.

Delivery 10 splits the command worker payload into `sup/cmdlink/`. Landing
emits the same standalone worker bytes, and source consumers validate/expand
the declared current closure. Vendor sources remain sealed and unchanged.

Delivery 11 moves large sync, plan admission/dependency and remedy test methods
into `sup/tests/support/remaining/`, preserving public classes, inheritance,
fixture helpers, fields and every original assertion.

Delivery 12 keeps one connected E2E scenario, original seam order and isolated
entry. Stage methods reside in `sup/tests/e2e/parts/`; `run.py` retains the common
fixture lifecycle and final report. All original Python/shell size debt retires.
