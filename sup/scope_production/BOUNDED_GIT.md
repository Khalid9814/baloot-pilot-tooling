# Issue2: Scope-only bounded Git reads

Base: main10b44c384eb2ae0a179ce727109b1c22ceaa3ad0. This is independent of paused
A5-15 source; no code was copied from that draft. No runtime/tests were executed.

`scope_production.git_reads.query(provider,args,limit)` accepts only inventory,
exact commit:path show/rev-parse, and full-OID cat-file type/size shapes. The live
branch requires the real Provider and invokes its existing trusted pilot_git.py
entry with the same repo; no direct Git fallback, shell, caller transport flags
or Provider-wide method change. Scope inventory gets8MiB, blobs get the minimum
of256KiB and the remaining2MiB source budget, stderr gets64KiB. selectors drain
both pipes in chunks, never buffer beyond limit+1, require EOF at exact limit,
and kill the dedicated readonly process group/reap on overflow, failure or the
existing120-second deadline. The group contains only the trusted Git reader,
not agents/models. Source/Owner/model admission guards remain the caller's job.

Blob reads first inspect the exact tree OID's type and size. Pinned GitHub blob
URLs resolve their cited commit:path OID first, then share the same preflight and
bounded read. This closes provenance.snapshot's former Provider.read→unbounded
show route without broadening Provider.read. Existing comment/tasks routes keep
their current contracts; this patch does not claim to bound all non-Git I/O.

Successful reads keep exact historical keys `git:`+json.dumps(tuple(args)) and
the returncode/stdout/stderr JSON shape, including Provider text newline
normalization. Source's Git blob hash still rejects normalization as exact byte
proof. New URL live reads additionally verify actual Git OID after normalization;
legacy recorded URL reads remain replayable with the historical sealed bytes.
No truncated success is recorded. OID/type/size query keys are additive.

Replay is selected before live execution by the actual Replay type and reads
only its sealed snapshots. Missing keys refuse; no filesystem/subprocess/git
fallback exists. Historical inventories/show records need no new metadata. New
metadata, when present, must be complete and consistent. Replay's pre-existing
eager whole-snapshot loader is unchanged; this patch bounds the Scope consume
and live subprocess buffers, not that global loader's initial allocation.

Callsites: contract.inventory/source/verify_payload; provenance.snapshot's
explicit GitHub blob and generic repo paths. ci_evidence owns producer's small
sources loop and must pass remaining=MAX_TOTAL_BYTES-sum(existing source bytes)
before each read. It also owns PN legacy closure + truthful entry revision.

Testing injection is confined to TestCase.enterContext/cleanup around _live in
synthetic fixtures. Production has no fixture mode/role bool/provider attr flag.
Existing assertions are unchanged, including the pinned-URL test refusing an
extra current-base Git interpretation. Its synthetic adapter serves the exact
pinned remote fixture bytes and records the Git inputs. Actual new private-Git
and real Snapshots/Replay tests use no synthetic live adapter, cover EOF+1,
compressed oversized OID refusal before show, remaining budgets, CRLF/hash,
pinned URL routing, missing Replay keys, unknown-provider/option refusal,
timeout kill/reap and stderr overflow. CI must execute these on the final head.
