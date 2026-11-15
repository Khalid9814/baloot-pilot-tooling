# Issue14: selected worker tools root

The legacy `.ap3-generations` launcher now resolves its code-dependency roots
from the generation verified by `code_generation.pinned`, before executing a
selected entry. It sets both `PILOT_TEST_TOOLS_ROOT` and
`CODEX_TASKS_DEVTOOLS`, replacing inherited live or external overrides. Gate,
manifest and Flutter helper expressions therefore select the same immutable
tools as direct references already rewritten into the generation.
The verified selected generation is resolved to an absolute path before export,
so a relative launch root cannot rebind a constructed helper after the entry
changes its working directory. Verification still precedes path resolution.

These are code roots, not a new location for runtime state. Existing state,
run, lock and companion-output aliases are unchanged. No mount, sandbox or
service isolation policy is relaxed. Missing/non-directory tools fail closed;
the launcher never falls back to the mutable live devtools tree. Internal
managed symlinks retain the existing type-first generation validation, while
outside/unmanaged targets remain refused.

The existing deterministic source transformation and full original-byte,
content/commit/type/mode verification remain unchanged. This unit does not claim
that source-text transformation was removed. The landed launcher already pins
its tools within the current mount and is not changed by this legacy-worker fix.
Sealed companion source is unchanged.

The added hosted tests exercise a real selected worker launch, constructed
paths, child environment inheritance, live-tree changes, pointer switches after
entry selection, inherited overrides,
invalid/missing tools and internal symlink forms. Local work is static only;
prepared tests do not establish runtime qualification until GitHub CI passes
the reviewed final head.

A4-05's common claim/evidence transaction and A4-02's durable typed producer
publication remain separate work. Merge send-back integration touches baloot's
shared source and must preserve the qualified mutation repair merged in PR72. A6-08's
complete two-host grant/custody/release invariant also remains open. This unit
does not sync, land, release the historical PR, or import runtime state.
