

---
REUSE BEFORE INVENT (Aqar supervisor rule 2026-11-01, adapted to Baloot AGENTS.md "Library-First Implementation", owner rule 2026-11-05 #1527).
FOR WRITERS: before you write any parser, resolver, scope/export/import analysis, path or module resolution,
schema/validation logic, date/crypto/encoding helper or any other generic capability, FIRST check whether a dependency
that is ALREADY installed in this repository (package.json, node_modules, the standard library) provides it, for
example the TypeScript compiler API (ts.createProgram, TypeChecker, getExportsOfModule, resolveModuleName), Prisma,
NestJS, Zod, yaml. If one does, use it. Record, BEFORE the code, one LIBRARY_ADMISSION line per need in the PR body:
`<need> | <library>@<installed version> | <exact API> | <documentation receipt: source, version, date> | <calling file>`
(or `LIBRARY_ADMISSION: none — <specific reason>`). Write it in the PR body
ONLY: never create an evidence/admission file inside the repository unless the
task's EXPECTED_FILES lists it. Where the prep Phase A/B
workflow applies,
also use the untracked pre-code archive record described in `rules/library-docs.md`.
For Baloot pilot tooling issues governed by LIB-GATE, follow the separate issue,
frozen plan and PR formats in `LIBRARIES.md`. Create a tracked admission file
only when the task's EXPECTED_FILES lists it. Small glue code is fine; do not rebuild a capability that an installed
library already provides; a missing library is never a reason to hand-write a
substitute (stop and say DEPENDENCY_REQUEST).
FOR REVIEWERS: block (as a real defect, cite file:line and name the library function that should be used) when the
diff re-implements a capability that an installed library already provides AND the hand-written version carries edge-
case risk (language semantics, parsing, resolution, security, hidden information, verifiers). Do not block small glue
code, and do not require a new dependency to be added. Also block a missing or untrue LIBRARY_ADMISSION when the diff
contains such logic (P1 in verifier, security, privacy or hidden-information paths).
