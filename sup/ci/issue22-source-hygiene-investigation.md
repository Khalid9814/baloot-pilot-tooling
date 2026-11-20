# Issue #22 source/runtime hygiene investigation

## Finding

The historical writer that made the live `D` alias resolve to a writable checkout is not identifiable from the source and Git history available in this repository. The current files contain hard-coded live aliases by design, so their presence alone does not establish which historical process changed the alias. No production filesystem or process state was inspected for this receipt.

## Current layout evidence

- `sup/run-landed.py` pins the verified generation at the deployment's `current` path, masks the deployment parent in the launch namespace, and binds `baloot-state` and `baloot-runs` from the separate runtime directory.
- `sup/code_generation.py` declares those same trees as runtime members; its sync packer excludes runtime members from source publication and preserves their separate storage.
- `sup/tests/systemd_landing_smoke.py` includes `baloot-state/probe` and `baloot-runs/probe` in the runtime-write probes. The landing runtime test executes an eligible `tracker-merge.sh` through the actual `run-landed.py` entry and checks that runtime output changed while both the installed source and checkout source bytes stayed equal.

## Limits

This is a source-level investigation receipt and a regression-test reference. It does not identify the historical writer, inspect the owner's deployed mount table, or qualify a production runtime. Hosted qualification remains the evidence for the landed test on its exact PR head.
