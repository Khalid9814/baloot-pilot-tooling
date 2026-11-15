# A5-15 rollout contract — dormant precursor

This module is not wired to a gate, health reader, CLI, probe or activation path.
It does not change the existing staged policy or close A5-15. It has no write,
subprocess, network, model, question-delivery or activation operation.

A proposal is canonical JSON with an exact schema. It names a purpose (`staged`
or `activate`), issued/expiry UTC timestamps, a nonce, and these bindings:

- Product repository, PR, candidate head and product main base.
- Explicit trusted tooling base, tooling commit and content generation.
- Host, boot and state identity.
- A checkpoint anchor preceding the later explicit Owner assent.
- For activation proposals only, the exact future executable probe artifact hash.

The proposal/query displays every field and its digest. A proposal is data;
neither its existence nor a CLI flag or text marker is authorization. The new
maximum issue-to-expiry window is 24 hours. This is a conservative implementation
policy, not a historical repair12 term. The owner must explicitly approve the
chosen window; no default or absent receipt grants a window.

`verify_owner_assent` consumes the real existing `Owner` interface: `block`
verifies chain inventory, external checkpoint and channel; `current` rejects
later applicable decisions, including malformed/refused ones. The verifier then
requires the exact canonical question, explicit affirmative answer, exact block
hash/line reference, a preceding checkpoint anchor, and current context and time.
It requires the full chain tip to match the checkpoint before and after validation;
a merely extending but un-echoed suffix cannot supply new approval. A proposal
issued before its approval cannot be consumed before that approval or at/after its
expiry. Unknown/nonfinite clocks fail closed. The same Owner object cannot cache
permission through revocation.

`OwnerAssent` means only current Owner assent to the displayed bytes. It is not a
signature, a live identity observation, a successful probe or installed permission.
The existing Owner chain/channel identity model is reused; independently deferred
signer/actor-impersonation work is not claimed solved. A caller-supplied binding is
not proof that the host/head/code were actually observed. Future production wiring
must construct and recheck it through trusted readers, never a flag or supplied
JSON bypass. Every later use must revalidate authority; serializing an assent is
not a substitute for doing so.

The existing Telegram bridge already accepts the exact `Approve ...?` question
as a closed button decision. Its real channel verifier rejects typed text in
place of authority and checks the retained callback against the exact question.
This unit neither sends a question nor changes that shared grammar.

## Separate work still required

1. Retain and independently verify an actual executable probe, including the real
   `--require-completion` path, GET-only/DryRun effects, logs and exact source/host/
   head/base/generation context. A stdout `PASS` or caller boolean is insufficient.
2. Wire bounded staging, activation and current-context rechecks transactionally
   into all independent completion/publication bypass consumers and health. No
   absent/invalid/lost authorization may silently become staging. Preserve full
   candidate/Owner/completion checks and never disable a gate to make a probe pass.
3. Document and qualify the intentional changes to legacy staging tests. Compare
   merge-slot behavior with Issue19 before this wiring; disjoint files alone do
   not prove those runtime contracts independent.

The new hosted tests exercise actual Owner chain/checkpoint/channel validation,
revocation, exact question/digest binding, expiry and all identity drift. They use
copied fixture evidence only. Existing tests/assertions are unchanged. Local
checks are static; runtime qualification remains GitHub CI on the final head.
