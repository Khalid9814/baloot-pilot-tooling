# Scoped-analysis boundary precursor

This unit adds a typed analysis request and response to the existing `position`
physical profile. It does not install or activate a scope producer, remedy stage,
scheduler, or model invocation. A1-04 remains open. Runtime qualification belongs
to GitHub-hosted CI for the final applied head; static verification is not proof
that the nested sandbox or model transport ran successfully.

`isolate.py --purpose scoped-analysis` requires position profile and flow,
`--prove`, an explicit agent/model/base, and the exact request SHA256. No extra
workspace, documents or mounts are allowed. The existing physical mounts,
network hosts, controls and full syscall/proxy verification remain in force.
The scoped Claude transport disables tools and MCP within that same boundary.
There is no direct model CLI fallback or shadow-proof acceptance in the caller.

Requests bind purpose, nonce, base, agent, model and analysis stage. Responses
bind that exact request and receive independent run/instance identities. They
remain JSON analysis evidence. Packet consumers reject this purpose, and a
packet position cannot satisfy the scoped-analysis proof contract. Historical
packet configs without the new purpose retain their original packet semantics.

The helper `scope_runner.invoke` is an available low-level interface only.
Before full proof verification, every proof member is checked as a regular,
non-symlink file and copied through pinned directory/file handles into a private
snapshot. The complete verifier consumes that stable copy; FIFO, socket,
directory, symlink and capture-time replacement are refused before proof reads.
It checks state/input/archive paths, rejects symlinks and nonregular members,
bounds request/response/diagnostic reads, and retains failure artifacts. An
oversized response retains only a labelled diagnostic prefix; it cannot become
success proof. Launcher failures, invalid replies and missing proofs are explicit
failures with retained attempt paths.

The boundary does not decide whether a technical scope is complete or authorize
new files. Future scope production must derive those decisions from the pinned
source, objective, measured Git base and explicit references, require both
independent reviews, and retain/consume/replay the full isolation proof.
It must also propagate explicit configuration and fixture adapters and apply the
existing reservation, fresh-capacity, retry/backoff/budget and reconciliation
policy before starting a child. Those activation contracts are separate work;
this precursor supplies none of their missing authority.

The legacy chooser receipt now names both scope helpers while retaining the
consumer unit's complete agreement and chooser closure. Entry/body certificates
record this behavioral extension and preserve every original extraction digest
and earlier behavior revision. The recursive strict inventory remains required.

Hosted regressions cover purpose/proof separation, malformed or missing binding,
symlink refusal before launch, bounded oversized output and retained failures.
The original 14 boundary tests and six hardening tests remain intact. No tests,
runtime, model calls or deployment were executed while preparing this unit.
