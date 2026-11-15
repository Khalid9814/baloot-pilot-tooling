# Full qualification on an Ubuntu runner

The hosted workflow selects Ubuntu 22.04 and explicitly installs Python 3.12.16
and bubblewrap 0.11.1. Ubuntu 24.04 remains the standalone local baseline
(Python 3.12 and pyparsing 3.1.1). Run on a fresh VM with sudo, apt access, npm registry access, and working
unprivileged user namespaces. No authentication or operator state is needed.
The install script installs bubblewrap and the suite's system/Python dependencies,
including `python3-markdown-it` for the companion overlap parser. Shell utilities
are explicitly installed through bash, coreutils, findutils, diffutils, grep,
sed, gawk, util-linux and procps; the preflight checks their executable resolution,
the five Python dependencies and libseccomp before emitting `env.sh`.
Node and npm come exclusively from the official Linux x64 Node `24.21.0` tarball.
`node-pins.json` pins that exact version, archive URL and SHA-256 from the official
release's `SHASUMS256.txt`; the release follows baloot-platform's
`.baloot-node-version` convention (there was no pilot-side Node pin).
The checksum was retrieved from nodejs.org via the browser tool on 2026-11-14
after shell DNS failed. No apt Node or apt npm is installed.
`install_node.py` verifies the committed SHA-256 before opening the archive and
uses Python's tarfile data filter to retain npm's safe internal symlinks.
Its downloads use the same no-proxy/no-redirect transport guard as Codex.
Node is verified and extracted unprivileged in `ROOT/node`, then published with
sudo into `/usr/local/lib/node-24.21.0`, owned by root and without group/other write
permission. Provisioning uses sudo to create `/usr/bin/node` and `/usr/bin/npm`
as symlinks to its `bin/node` and `bin/npm` (apt also requires sudo). Existing
installation directories are refused. The npm link is required because the
production sandbox uses `PATH=/usr/bin:/bin`.
The destination selector imports `SYSTEM_TREES` from `sup/isolation_policy.py`:
the current `/usr` bind covers `/usr/local/lib`, while `/opt` is not mounted.
If policy changes, the selector considers `/opt/node-<version>`, then
`/usr/lib/node-pinned-<version>`, and fails if none is covered by an existing bind.
`PILOT_NODE_INSTALL/bin` leads PATH, preserving bundled npm. Both the production
sandbox and outer wrapper already mount `/usr` read-only, so no extra Node bind
is needed. The former wrapper-only bind has been removed. Every existing
isolation setting and kernel preflight is retained.
Before publishing `env.sh` or success, provisioning requires the exact pinned
`node --version`, a working nonempty `npm --version`, acceptance of
`node --test-isolation=none --version`, and the same Node at `/usr/bin/node`.
In both install and local modes, `/usr/bin/node` and `/usr/bin/npm` must resolve
strictly to real files beneath existing system trees from the imported production policy;
a `/tmp` installation or dangling link fails before `env.sh` or success.
The system node/npm check runs with the production `PATH=/usr/bin:/bin` too.

The script then
queries official npm metadata for the exact `@openai/codex@0.162.1` launcher and
`0.162.1-linux-x64` native package. `codex-pins.json` records both official
tarball URLs and SHA-512 integrity values, with the metadata retrieval receipt.
Install mode currently admits only Linux x86_64. Missing metadata, any mismatch,
and every HTTP redirect fail closed. Both downloaded tarballs must match the
committed hashes before either is opened or extracted, using Python's tarfile
data filter. The verified packages are placed directly in the CLI package layout;
there is no npm dependency resolution, second fetch or lifecycle execution.
`codex-npm-metadata-{launcher,linux-x64}.json` retains fresh registry responses in
the disposable root. Update the pins, install_codex.py and prepare.py together
and requalify.
The initial receipt is a hash-verified replay of npm's public registry HTTP cache
(retrieved 2026-11-06); fresh retrieval in the repair session failed DNS. Install
mode always requires fresh matching metadata and has no cache fallback.

```sh
export PYTHONDONTWRITEBYTECODE=1
unset GIT_DIR GIT_WORK_TREE PILOT_TEST_ROOT
bash sup/ci/provision.sh --install "$PWD" "$RUNNER_TEMP/pilot-qualification"
source "$RUNNER_TEMP/pilot-qualification/env.sh"
PILOT_TEST_LOG_DIR="$RUNNER_TEMP/selftest-logs" bash "$PILOT_TREE/sup/selftest.sh"
PILOT_TEST_LOG_DIR="$RUNNER_TEMP/e2e-logs" bash "$PILOT_TREE/sup/tests/e2e/run.sh" "$PILOT_TREE"
```

ROOT must not exist and must be outside the repository. The environment file is
created only after the real wrapper passes its namespace and read-only candidate
probe. Failure to create user namespaces is a hard error (including AppArmor or
kernel denial); there is no test skip, sysctl change, AppArmor relaxation or
unsandboxed fallback. A runner with such a denial cannot qualify this suite.

`prepare.py` reuses `landing.assemble_candidate`, which validates the complete
repository companion manifest, copies its reviewed members and applies the same
candidate overrides and runtime-directory assembly as landing. It exports
`PILOT_TEST_TOOLS_ROOT` as the resulting `generation/codex-tasks` directory.
`test-isolated.sh` binds the assembled tools read-only in the kernel for every
qualification command. Source modes are preserved so bootstrap fixtures can copy
the snapshot into their private writable hosts. The repository is not chmodded.
No tools are discovered from an operator installation.

The wrapper requires physical absolute directories for `PILOT_CODEX_INSTALL`,
`PILOT_TEST_TOOLS_ROOT`, `PILOT_TEST_HOST_HOME`, and `PILOT_TEST_HOST_CONFIG`.
The last must be the physical `.config` directory of the declared host home;
provisioning creates it if absent. That directory is masked by a private tmpfs,
just as the prior operator-specific config path was. Candidate, companion and
CLI paths cannot be underneath that mask. `PILOT_TREE` defaults only to the
wrapper's own repository. An optional `PILOT_TEST_LOG_DIR` must be absolute.
For an outer invocation the resolved host home must equal the invoking `HOME`.
For nested qualification (including `landing.check_companions`), the wrapper
sets `PILOT_TEST_CONTEXT` to a fresh random token. A matching record is mounted
read-only at `/run/pilot-test-isolation.json`; its backing directory is outside
the writable test tree and hidden by the private `/tmp`. `/run` is replaced by
this context directory. Inputs below `/run`, or covering the context backing
directory, are refused. The original host home is bound read-only before its
config mask, so its identity survives even for a test home under `/tmp`.
Nested calls require that token, the recorded physical host-home and private-HOME
device/inode identities, and an exact tmpfs mount on the original host config
(`findmnt`, supplied by util-linux). Each nested wrapper repeats the mask and
issues its own context. Clearing `PILOT_TEST_ROOT` does not affect this check.
An environment token without the read-only record is refused, including an empty
token; changing either home to a decoy or changing/removing the token also fails.
Read-only root/candidate/tools/CLI mounts, private tmp/home/state, PID namespace,
synthetic CLI login files, credential removal and the write-boundary probe are
retained. An explicit user namespace and no-bytecode setting are added. This
wrapper remains the existing filesystem boundary; E2E additionally uses its
existing network-filter entrypoint.

For an offline simulation only, copy a real installation (including its platform
package) outside the repository, use a fresh clone with the proposed changes
overlaid, and run under `env -i HOME=/tmp/... PATH=/usr/bin:/bin`:

```sh
bash sup/ci/provision.sh --local "$PWD" /tmp/qualification /tmp/codex-package
source /tmp/qualification/env.sh
```

Local mode validates the same exact package version and runs the same kernel
preflight. It also requires an already installed Node matching `node-pins.json`,
a working npm and the required isolation flag at both Node paths. It never
changes `/usr/bin/node`. It deliberately does not claim to exercise apt or retrieve npm
metadata; those remain installation checks. Neither mode runs the CLI against a
model or reads operator login/config contents.

`land.sh --dry-run` still requires a committed, clean candidate and a retained
active-generation receipt. That deployment qualification is separate from a
fresh runner's selftest/E2E commands; do not bypass its clean-tree or deployment
checks. The hosted workflow below provides fresh-runner qualification.

## GitHub pull-request gate (G01)

`.github/workflows/pilot-qualification.yml` runs the existing complete selftest
and connected E2E only when a pull request transitions from draft to ready for
review. It uses a fresh Ubuntu 22.04 runner, immutable action commits, read-only
repository permission and no persisted checkout credential. The policy anchor
comes from GitHub's PR base, never from candidate code. Full history
is fetched and `PILOT_SIZE_GIT_ROOT` names that checkout for the Git-free
assembly. Provisioning, namespace enforcement and pinned dependency checks are
mandatory; there is no skip or unsandboxed fallback. E2E still runs after a
selftest failure if provisioning succeeded, while the job remains failed.
Logs are retained on success and failure. No model request or deployment runs.

### Draft-to-ready cost gate

Create each new PR as a draft. Complete static checks and explicitly request
GitHub Codex review on the final head while it is still draft; request that review
manually if automatic review does not run on drafts. Resolve all actionable
findings and re-review any changed head. Only then mark the PR ready for review,
which starts one complete hosted qualification for that published candidate.
This gate changes scheduling, not the qualification suite, isolation, artifacts,
required job name or final-head review/merge requirements.

Before any further edit or push to a ready PR, convert it back to draft. Wait for
GitHub to reflect draft state and cancellation of any old qualification, push the
changes, finish static checks and a clean Codex review for the new head, then mark
it ready again. A PR opened directly as ready does not start this workflow: first
convert it to draft, then perform the same draft-to-ready sequence. Labels,
comments, review submissions and ordinary draft pushes never start the expensive
job. There is no automatic duplicate qualification on a push to main after merge.

The workflow listens to `ready_for_review`, `converted_to_draft`, `synchronize`
and `closed`. Only a `ready_for_review` event whose PR is not draft admits the
`Pilot selftest and E2E` job. The other three events enter the same PR concurrency
group to cancel obsolete work, but their qualification job is skipped before a
runner is allocated. Different PRs have different groups. GitHub does not promise
concurrency event ordering: do not toggle draft/ready rapidly or push while
qualification is running. If a delayed event cancels the intended final run,
inspect the event/head and current PR state before a deliberate recovery action.

A skipped or cancelled workflow/job is not qualification evidence, even if
GitHub presents its check as non-blocking or successful. Require the actual
successful provisioning, full selftest, connected E2E and identity/artifact
checks for the current head; draft status and a green summary alone are not the
merge gate. The workflow uses the event snapshot, so recheck the current PR head
and review immediately before merging. Existing evidence rules below still apply.

Rerun a failed or cancelled qualification only for a recorded, understood
transient infrastructure/cancellation reason, with unchanged candidate head and
PR still ready. A rerun uses the original event snapshot; do not rerun an old
head or treat it as qualification of a new one. Test, source or review failures
require the draft/edit/static-review/ready cycle instead of automatic retries.
Keep the reason and run-attempt identity with the final evidence. This policy
is not active until its workflow change is published; it does not retroactively
remove already queued runs or the predecessor workflow's main-push trigger.

While the predecessor main-push trigger still exists, the supervisor may suppress
only its duplicate post-merge run using `[skip ci]` in the final merge commit
message, after the PR head has complete successful qualification and a clean
same-head Codex review, and only under the fresh base/tree integration proof
below. Verify the actual merged tree afterward. Never put a skip directive in a
candidate commit, use it instead of required head qualification, or bypass an
actual required merge/main check. The draft-to-ready workflow removes the
normal need for this transitional duplicate-run suppression.

Qualification checks out the ready-for-review event's exact PR head,
not the default pull-request merge ref. Before provisioning it verifies the
checkout against that event-provided SHA and retains
`pilot-logs/qualification-identity.json` with the candidate, actual checkout,
trusted base, event SHA, run ID and attempt. The event SHA can still identify a
synthetic merge commit; it must not be confused with the tested checkout.
This qualifies the candidate itself, not its integration with a newer main.

An unchanged qualified head may retain its evidence when the CI-recorded trusted
base is its ancestor, that base's tree equals current main's tree, and a clean
three-way merge with current main produces exactly the qualified candidate tree.
Record the commit/tree identities and merge calculation; recheck head and main
immediately before merging and verify the actual merged tree afterward. This
supplies integration evidence without claiming another SHA was reviewed or
qualified. Repository ancestry or merge-queue requirements still apply if enabled.
Otherwise integrate changed source normally and obtain review and qualification
for the new candidate head.

For merge review, inspect the existing run and its identity artifact, require
successful provisioning, complete selftest and connected E2E, then compare the
candidate SHA with the PR's current head again. A changed head needs new evidence.
A missing artifact, skipped/failed step or inaccessible run does not establish
qualification. Require a Codex review for that same head with no unresolved
error findings before merging, as directed by the owner. A review of an older
head is not sufficient. Run `43621355633` on
`aa86b9b5103c2ba0639a5163bfc2c83435c87b5b` is historical evidence only.

The Codex cloud development environment is deliberately limited to editing,
review and static checks. Local bubblewrap failure does not block that work or
trusted static tool installation, but prohibits application execution and
sandbox-dependent tests. Do not run `provision.sh` there or weaken isolation;
use this hosted workflow for runtime qualification. Do not import production
state/secrets, start the live pilot, invoke paid model calls or deploy as part of
this development workflow. The static-only scope remains in force even if a
later prerequisite probe succeeds; that alone does not qualify runtime use.

After a successful real run, repository administration must require the check
`Pilot selftest and E2E` for main, require reviewed changes, and disallow direct
unreviewed updates. Workflow installation alone does not establish branch
protection. A failed provisioning or qualification run must block the merge;
do not rename, bypass or downgrade the check to make a candidate pass.

The last observed enforcement state is recorded in [ROADMAP.md](../../ROADMAP.md).
Main was observed as unprotected with no repository rulesets. The owner authorized
the supervisor to complete the plan while manually enforcing exact-head GitHub
Codex review and qualification before every merge. This process does not enable
GitHub branch protection; preserve the administration gap until new API evidence
establishes a change.

The hosted 24.04 image denied the mandatory bubblewrap UID mapping. Hosted
26.04 passed an outer namespace but denied nested namespaces in the actual suite.
The 22.04 image needs newer runtimes: its Python 3.10 lacks hashlib.file_digest
and bubblewrap 0.6.1 lacks --disable-userns. Hosted provisioning therefore builds
bubblewrap 0.11.1 from its SHA-256-verified official release archive, unprivileged,
then installs the binary root-owned with mode 0755. Python is pinned separately.
No sysctl, AppArmor, setuid or sandbox flag changes are made. Provisioning now
requires two nested real wrappers to pass before publishing its environment.

Selftest streams the enforcement suite into both its retained file and the CI
log. The workflow bounds selftest to 30 minutes (timeout is failure), leaving
time for the mandatory E2E and evidence upload within the 45-minute job limit.

Python is pinned to 3.12.16 with setup-python under
`/usr/local/lib/pilot-python`, an existing production read-only system bind.
The interpreter and eight direct/transitive dependency versions are fixed in
`qualify_python.sh`, preserving the Python 3.12 AST inventory and parser baseline.
After apt finishes, the cache is root-owned and not group/other writable, and
`/usr/bin/python3` resolves to that exact runtime. No `/opt` mount is added.
The enforcement runner retains complete unittest discovery and exit semantics,
prints failures immediately, and emits a traceback every 120 seconds inside a
long-running test so blocked subprocess calls are diagnosable.

Standalone `--install` retains distro Python and bubblewrap and the same mandatory
preflights. `--local` remains offline. Hosted Actions requires PILOT_CI_PYTHON;
only that explicit setup-python path (or GITHUB_ACTIONS=true) selects hosted
runtime installation. A hosted run missing its pin fails closed. Standalone
Ubuntu 24.04 must itself permit both namespace levels to qualify.

The Python shared library is registered with ldconfig after ownership is locked.
The existing production `/etc/ld.so.cache` bind resolves it without inheriting
setup-python's LD_LIBRARY_PATH; a cleared-environment import probe is mandatory.
Nested provisioning invokes the assembled wrapper, so a source checkout below
`/tmp` remains valid after the private tmpfs hides the original source path.
The pilot-flow fixture rewrites the actual heavy.sh root assignment and gives
its private lock acquisition a two-second deadline; it never waits on host locks.
