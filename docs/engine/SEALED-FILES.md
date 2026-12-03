# Sealed files: what they are and how a change is recorded

Some files are byte-pinned so that a change cannot slip in unreviewed. Hosted
`pilot-qualification` fails with messages such as `changed prep closure member`,
`changed baloot closure member`, `changed function body`, `moved method bytes differ`
or `changed public entry` when one of them changes without a matching record.
Specs that change either closure manifest must also list that manifest under
`Sealed files`; its bootstrap entry is the pin owner.

Before changing a file, check whether it is listed in any of these records.
Spec preflight treats a tracked file as sealed when a tracked repository file
contains either its quoted path in a recognized record or its exact SHA-256
digest. Digest ownership is derived from the selected tree, so digest-only
closure, payload and entry pins do not depend on a maintained path table.

| Record | What it pins | How a change is recorded |
| --- | --- | --- |
| `sup/prep/closure.json` | prep closure members (`files`) | new SHA-256 in `files`; the `hexdigest() != '...'` pin of the manifest in `prep.sh`; `entry_sha256`/`closure_sha256` in `sup/prep/behavior-revisions.json`; regenerate the canonical wiring delta parts listed in `wiring_delta_parts` and update their digests, `wiring_delta_sha256` and `current_wiring_sha256` (verifier: `sup/checks/prep_certificate.py`, test: `sup/tests/test_prep_wiring_parts.py`). Changed `sup/prep/*.sh` stages also need a `behavior_revisions` entry. |
| `sup/baloot/closure.json` | baloot closure members | new SHA-256 in `files`; the manifest pin in `baloot.sh`; `current_entry_sha256`/`current_closure_sha256` in `sup/baloot/current-wiring.json`. Only ordered, declared revision records are accepted by `sup/checks/baloot_wiring_revision.py`. The generic chain verifier keeps the closed member set, immutable history requirements, and exact rewrite rules for gate, review, enforcement, and review-batch changes. Any other member or transition remains refused. |
| `sup/*/extraction.json` (`functions`) | moved function bodies | update `behavior_body_sha256` and append to `behavior_reason` (body after the header, with `_module_context['x']` replaced by `x`). Signatures are compared with `ast.dump` on Python 3.12. |
| `sup/*/test-extraction.json`, `sup/tests/support/*/extraction.json` | moved test methods | add or update an entry in `sup/checks/method-behavior-revisions.json` (`original_sha256` = certified digest, `adapted_sha256` = new digest of the method text with `self.<api>.` removed, plus a reason). |
| same files (`entry_sha256`) | the public test entry file | add or update `sup/checks/entry-behavior-revisions.json`. |
| `sup/tests/runtime-entry-inventory.json`, files in `sup/checks/other-text-debt.json` | byte-frozen | never edit. New modules go in a `sup/` subpackage, not directly in `sup/` or the repository root. |

Rules for agents:
- Record a change only through these existing mechanisms, and only for the change the
  task asks for. Never widen a verifier or add a new declaration inside a feature PR.
- If the task needs a sealed member that no mechanism accepts (for example a baloot
  closure member other than the declared ones), stop and say so in the final message
  instead of changing the file.
- Run the matching tests (`test_prep_wiring_parts`, `test_baloot_current_wiring`,
  `test_*_extraction`, `test_method_behavior_revisions`) on Python 3.12 before finishing.
