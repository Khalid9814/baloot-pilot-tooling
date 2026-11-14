# Source structure

`prep.sh` is the preparation entry. It preserves slot arguments, environment,
service paths and exit contracts. Its one retained owner-grant function serves the existing Telegram source
consumer; its explicit ordered stages live in
[`sup/prep/`](sup/prep/README.md); start there for preparation changes.

The other existing entries retain their paths. Their structural migrations are
S2–S12 in the repair12 agreement; no universal size-compliance claim is made by
S1. Existing Python libraries remain under `sup/` until their assigned split.
Tests remain flat at `sup/tests/test_*.py`; shared fixtures live in
`sup/tests/support/` and have no discovered test methods. E2E remains one
connected scenario at `sup/tests/e2e/run.sh`.

Maintained verification:

- `python3 -B sup/checks/verify_prep_extraction.py`: byte map, parent Git blob
  reconstruction, recursive shell syntax, 86 function declarations, wiring diff.
- `python3 -B sup/checks/size_guard.py --base <trusted-PR-parent>`: tracked
  first-party Python/Shell cap, with frozen migration debt. The initial base is
  `0c06debbdf31e8d3bd2101eaeb433303917978d8` (accepted only with explicit
  `--migration`). Selftest requires `TRUSTED_PR_BASE` from the supervisor and
  enforces the guard as part of its script check. Never use a candidate-selected
  head as the trust anchor. For a frozen artifact without `.git`, also supply
  `PILOT_SIZE_GIT_ROOT` pointing at its source checkout; the guard reads candidate
  bytes from `PILOT_TREE` and Git history/tracked names from that checkout.
- `sup/checks/size-debt.json`: exact path/base-blob/count, frozen against that
  initial base. A trusted parent may only retire entries. Existing debt cannot
  grow beyond either its original or immediately preceding base size.
- `sup/checks/other-text-debt.json`: initial report of other first-party text
  over 600 lines, scheduled for S12. Use `--report <path>` for a current report.
  Extensionless/shebang scripts and script suffixes other than `.py`/`.sh`
  remain report-only under the agreed S1 cap; their enforcement is an explicit
  S12 follow-up. This round does not claim universal script-cap enforcement.

`companion/` is an explicit vendor exception: byte-identical imported code sealed
by `companion/manifest.json`, whose provenance is verified by `sup/landing.py`.
This unit does not change companion bytes or their manifest. Splitting that
source requires a separate owner-approved provenance migration.

New modules and checker files may be hidden by this worktree's shared Git info
exclude. The supervisor must force-add the complete delivered new-file manifest
before qualifying a committed candidate. No commit is made by this unit.
