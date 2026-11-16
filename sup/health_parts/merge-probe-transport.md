# Private probe transport

These new helpers prepare complete private snapshots, copy immutable local Git
objects into a config-independent repository, and provide bounded child spooling and a GET-only
Unix broker with exact qualified child dispatch. The observation and rollout
modules compose these helpers with actual Task consume/check orchestration and
Completion; this transport cannot itself grant staging or activation authority.

No source repository config/template/hooks/environment is executed. No product
checkout, remote Git fetch, POST, model or agent is admitted. The trusted dispatcher admits exact run() shapes, never direct Popen.
It is a refusal guard, not an OS sandbox: child safety depends on the
closed qualified scripts/argument/environment graph, with all writes private.
Unknown calls fail closed. API JSON cannot select a command or executable.
Both the landed `pilot_git.py` and the exact inventory-bound private copy are
accepted for the closed object-read grammar. Fresh `main` uses the same bounded
private client subprocess as other broker GETs, validates the named branch and
full commit identity, and never substitutes a cached local base. The verifier's
direct socket access remains forbidden.
Scope keeps its existing bounded reader, separate stdout/stderr byte limits,
EOF/deadline handling and dedicated child process-group cleanup. Its module-local
transport admits only the exact private `pilot_git.py`, private repository and
existing Scope read grammar with fixed pipes and session settings. Generic direct
`Popen`, arbitrary arguments, foreign repositories and environment/FD overrides
remain refused. This changes transport routing, never a Scope verifier result.
Host standard executable/library availability is a prerequisite, not relaxed
isolation policy. Complete source authorities and Scope stores stay private;
retained diagnostics expose hashes/type/locations rather than bodies or secrets.

Hosted private fixtures exercise actual broker exchange, local Git object copy,
poisoned configuration, forbidden argv/env, nonregular stores, and full existing
Scope proof consumption after original proof stores are removed. They do not
claim physical qualification or live acceptance. No local runtime was executed.
Hosted coverage also combines the real private client, GET broker and parent
I/O guard, including private Git reads and direct-socket refusal. Source checks
alone do not establish that these hosted cases passed on a candidate head.
The Scope cases consume synthetic sealed proofs from copied stores through the
actual Provider and reader, and check exact-size/oversized real Git blobs under
the same I/O guard. Synthetic proof seeding remains explicitly separate from
actual consumption and supplies no production authority or physical proof.
Temporary proof cleanup may resolve a mutation through a tracked private
directory descriptor. Its current device/inode, physical path and descriptor
link must still match; foreign, unknown, moved/reused handles and escaping paths
remain refused. This permits the existing symlink-safe `rmtree` cleanup without
granting mutation authority over read-only source roots or other host paths.
